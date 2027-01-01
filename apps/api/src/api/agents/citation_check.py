"""Check the cited claims of a saved answer and find the sentence that supports each one.

A decision model picks one numbered sentence from the cited passages, or "none". It can
only choose from the list, so a quote is always text from the passage. The result is a
hint for the reader. A failed or unfinished check leaves the claim unchecked, and an
outdated source still counts as support."""

from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from engine.dto import CitationCheckDTO, CitationDTO
from engine.providers.decisions import Decision, DecisionProvider
from engine.providers.usage_context import usage_context

log = logging.getLogger(__name__)

NONE = "none"
MAX_CLAIMS = 40
WORKERS = 8
TIMEOUT_SECONDS = 15
MAX_SENTENCES = 250
_OPTION_CHARS = 200

_MARKERS = r"\[[\d,\s]*\d[\d,\s]*\](?:[\s,]*\[[\d,\s]*\d[\d,\s]*\])*"
# Keep in step with `numberedClusters` in apps/web/src/lib/citations.ts. Both count
# marker groups in order and skip code, so a saved `marker` finds its badge again.
_CODE_OR_MARKERS = re.compile(rf"```[\s\S]*?(?:```|$)|`[^`\n]*`|(?P<refs>{_MARKERS})")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?![a-z\[])")
_ANSWER_BREAK = re.compile(r"\n+|(?<=[.!?\]])\s+(?![a-z\[])")
_BLOCK_START = re.compile(r"\s*(?:#{1,6}\s|[-*+]\s|\d+[.)]\s|>|\|)")
_BLOCK_PREFIX = re.compile(r"\s*(?:(?:(?:#{1,6}|[-*+]|\d+[.)])\s+|[>|]\s*)(?:\[[ xX]\]\s+)?)*")
_HAS_WORD = re.compile(r"\w")


@dataclass(frozen=True)
class Claim:
    text: str
    before: str
    refs: tuple[int, ...]
    """0-based positions in the citation list."""
    markers: tuple[tuple[int, tuple[int, ...]], ...]
    """Each marker group in the claim: its number in the answer and its citations."""


def split_passage(content: str) -> list[str]:
    """Sentences as exact pieces of `content`, so the reader's view can find them again."""
    blocks: list[tuple[int, int]] = []
    start: int | None = None
    position = 0
    for line in content.splitlines(keepends=True):
        begins = _BLOCK_START.match(line)
        if start is not None and (begins or not line.strip()):
            blocks.append((start, position))
            start = None
        if line.strip():
            if start is None:
                start = position
            if re.match(r"\s*(?:#|\|)", line):  # headings and table rows are one line
                blocks.append((start, position + len(line)))
                start = None
        position += len(line)
    if start is not None:
        blocks.append((start, position))

    out: list[str] = []
    for begin, end in blocks:
        text = content[begin:end]
        prefix = _BLOCK_PREFIX.match(text)
        text = text[prefix.end() if prefix else 0 :]
        is_row = content[begin:end].lstrip().startswith("|")
        for piece in [text] if is_row else _SENTENCE_END.split(text):
            piece = piece.strip().rstrip("|").strip()
            if _HAS_WORD.search(piece) and piece not in out:
                out.append(piece)
    return out


def find_claims(answer: str, citation_count: int) -> list[Claim]:
    groups: list[tuple[int, int, int, tuple[int, ...]]] = []
    for match in _CODE_OR_MARKERS.finditer(answer):
        if match["refs"]:
            refs = tuple(
                dict.fromkeys(
                    int(n) - 1
                    for n in re.findall(r"\d+", match["refs"])
                    if 1 <= int(n) <= citation_count
                )
            )
            groups.append((len(groups), match.start(), match.end(), refs))

    claims: list[Claim] = []
    before = ""
    begin = 0
    breaks = [m.span() for m in _ANSWER_BREAK.finditer(answer)] + [(len(answer), len(answer))]
    for end, following in breaks:
        inside = [g for g in groups if begin <= g[1] < end]
        text = _clean(answer[begin:end])
        refs = tuple(dict.fromkeys(ref for g in inside for ref in g[3]))
        if refs and _HAS_WORD.search(text):
            claims.append(Claim(text, before, refs, tuple((g[0], g[3]) for g in inside)))
        if text:
            before = text[-300:]
        begin = following
    return claims


def check_citations(
    decider: DecisionProvider,
    *,
    project_id: UUID,
    question: str,
    answer: str,
    citations: list[CitationDTO],
) -> list[CitationDTO]:
    """The citations with their checks. A list, even an empty one, means checked."""
    claims = find_claims(answer, len(citations))[:MAX_CLAIMS]
    checks: list[list[CitationCheckDTO]] = [[] for _ in citations]
    if claims:

        def run(claim: Claim) -> dict[int, str | None] | None:
            with usage_context(project_id, "chat.check_citations"):
                return check_claim(decider, question, claim, citations)

        # Not a `with` block: leaving one would wait for requests past the time limit.
        pool = ThreadPoolExecutor(min(WORKERS, len(claims)))
        futures = {pool.submit(run, claim): claim for claim in claims}
        done, _ = wait(futures, timeout=TIMEOUT_SECONDS)
        pool.shutdown(wait=False, cancel_futures=True)
        for future in done:
            if future.exception() is not None:
                log.warning("citation check failed", exc_info=future.exception())
                continue
            quotes = future.result()
            if quotes is None:
                continue
            for marker, refs in futures[future].markers:
                for ref in refs:
                    checks[ref].append(
                        CitationCheckDTO(
                            marker=marker, supported=bool(quotes), quote=quotes.get(ref)
                        )
                    )
    return [
        citation.model_copy(update={"checks": sorted(found, key=lambda check: check.marker)})
        for citation, found in zip(citations, checks, strict=True)
    ]


def check_claim(
    decider: DecisionProvider, question: str, claim: Claim, citations: list[CitationDTO]
) -> dict[int, str | None] | None:
    """The supporting sentence for each cited passage. Empty when nothing supports the
    claim, None when the passages are too long or the model refused to check them."""
    sentences: list[tuple[int, str]] = [
        (ref, sentence) for ref in claim.refs for sentence in split_passage(citations[ref].content)
    ]
    # "none" takes one of the options.
    if not sentences or len(sentences) > min(MAX_SENTENCES, decider.max_options - 1):
        return None
    answers = decider.decide(
        _input(question, claim, sentences, citations), _questions(claim, sentences)
    )
    if "support" not in answers:
        return None
    picked = _pick(answers["support"], sentences)
    if picked is None:
        return {}
    quotes: dict[int, str | None] = {picked[0]: picked[1]}
    for ref in claim.refs:
        if ref not in quotes:
            other = _pick(answers.get(f"source_{ref + 1}"), sentences)
            quotes[ref] = other[1] if other else None
    return quotes


def _input(
    question: str, claim: Claim, sentences: list[tuple[int, str]], citations: list[CitationDTO]
) -> str:
    lines = "\n".join(
        f"S{i} ({citations[ref].filename}): {' '.join(sentence.split())}"
        for i, (ref, sentence) in enumerate(sentences, start=1)
    )
    before = f"Text before the claim: {claim.before}\n\n" if claim.before else ""
    return (
        f"User question: {question[:1000]}\n\nSentences from the cited sources:\n{lines}\n\n"
        f"{before}Claim in the answer: {claim.text}"
    )


def _questions(claim: Claim, sentences: list[tuple[int, str]]) -> dict[str, dict[str, Any]]:
    options = {
        f"S{i}": (ref, " ".join(sentence.split())[:_OPTION_CHARS])
        for i, (ref, sentence) in enumerate(sentences, start=1)
    }
    questions: dict[str, dict[str, Any]] = {
        "support": {
            "type": "choice",
            "instructions": (
                "Which sentence is the main support for the claim? The claim may use other "
                "words, combine several sentences or follow from them by calculation. Check "
                "every name, number, date and condition. Choose none if any of them is wrong "
                "or missing in the sentences."
            ),
            "criteria": {
                **{key: text for key, (_, text) in options.items()},
                NONE: (
                    "The sentences do not support the claim, or a name, number, date or "
                    "condition in it differs from them."
                ),
            },
        }
    }
    if len(claim.refs) > 1:
        # Only for highlighting. A source may support just a part of the claim.
        for ref in claim.refs:
            own = {key: text for key, (owner, text) in options.items() if owner == ref}
            if own:
                questions[f"source_{ref + 1}"] = {
                    "type": "choice",
                    "instructions": "Which of these sentences supports a part of the claim?",
                    "criteria": {**own, NONE: "None of these supports any part of the claim."},
                }
    return questions


def _pick(decision: Decision | None, sentences: list[tuple[int, str]]) -> tuple[int, str] | None:
    if decision is None or decision.choice == NONE:
        return None
    return sentences[int(decision.choice[1:]) - 1]


def _clean(text: str) -> str:
    """The claim as a reader sees it."""
    text = _CODE_OR_MARKERS.sub(lambda m: "" if m["refs"] else m[0], text)
    text = re.sub(r"[ \t]+(?=[.,;:!?]|$)", "", re.sub(r"[ \t]{2,}", " ", text))
    return _BLOCK_PREFIX.sub("", text, count=1).replace("**", "").strip()
