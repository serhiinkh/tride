"""Synthesizer node — composes specialist evidence into the final
markdown answer with `[N]` inline citations.

This is the only node that streams text. All other nodes (planner,
specialists) call the LLM in block-and-show mode if they need it. The
runner watches `astream_events` for the synthesizer's chat-model
stream and forwards each chunk as an SSE `text_chunk` event.

Citation indexing: the runner concatenates `evidence[i].citations` (in
node-execution order) to produce the cumulative citation array. The
synthesizer's prompt receives an evidence block where each citation is
labeled `[N]` matching its position in that array. The model is
instructed to cite using those exact numbers — same scheme the
monolithic agent used."""

from __future__ import annotations

import logging
from urllib.parse import urlparse
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.types import StreamWriter

from api.agents.graph.chat_model import get_synthesizer_chat_model
from api.agents.graph.state import AgentState
from engine.config import get_settings
from engine.providers import get_llm_provider, resolve_gemini_auth
from engine.providers.usage_context import usage_context
from engine.providers.usage import model_call

log = logging.getLogger(__name__)


# Hard cap per chunk body to keep the synthesizer's prompt bounded.
# Reading-order chunks already average ~1k chars; this protects against
# the deep_diver pulling in a single giant table chunk.
_MAX_CHUNK_CHARS = 2000
# Cap on total evidence body. If somehow we exceed, prefer earlier
# evidence (planner chose those first).
_MAX_EVIDENCE_CHARS = 60_000


_SYSTEM_PROMPT = (
    "You are a knowledge-base assistant. The user asked a question and "
    "specialist agents gathered evidence from the project's documents. "
    "Compose a clear, well-grounded answer using ONLY the evidence "
    "provided below.\n\n"
    "Citation rules (MANDATORY):\n"
    "- Each citable evidence chunk is labeled with `[N]` (an integer). "
    "Cite facts inline by appending the matching `[N]` after each "
    "supporting claim. Multiple citations: `[1][3]`.\n"
    "- HARD RULE: only emit `[N]` for numbers you can literally see "
    "in the evidence below. If the evidence section is empty, or "
    "contains only walker scaffolding / deep_diver background (neither "
    "carries `[N]` labels), write the ENTIRE answer with NO `[N]` "
    "markers at all. Inventing numbers is the worst possible failure "
    "mode — they render as broken badges in the UI.\n"
    "- Evidence sections are separated by `--- WALKER — ... ---` / "
    "`--- SEARCHER — ... ---` / `--- DEEP_DIVER — ... ---` headers. "
    "Those headers and the section names (walker / searcher / deep_diver) "
    "are INTERNAL scaffolding for you to reason with — NEVER reproduce "
    "them in your answer. In particular, do NOT write `[walker: X]`, "
    "`[deep_diver: Y]`, `[searcher: Z]`, or any other bracketed "
    "label that names a source node or a filename. The ONLY square-"
    "bracket pattern you may emit is `[N]` for a citation digit you "
    "actually see in the evidence.\n"
    "- WALKER evidence is corpus structure (folder tree, file lists "
    "with summaries). Use it to give shape to the answer but it has "
    "no `[N]` labels and is NOT citable.\n"
    "- SEARCHER evidence carries the citable chunks (those have `[N]` "
    "labels). DEEP_DIVER evidence is background reading you may quote "
    "or paraphrase — but it also has no `[N]` labels, so do not cite "
    "it with `[N]` either.\n\n"
    "Answer style:\n"
    "- Match length to question complexity. Specific factual "
    "questions stay concise (2-4 sentences).\n"
    "- Overview / summary / comparison questions get a structured "
    "answer: a one-sentence lead, then 3-6 short bulleted sections "
    "with bold sub-headings (e.g. **Core functionality:**, "
    "**Security:**) covering concrete facts from the evidence. "
    "NO meta-commentary like 'this project includes documents about "
    "X' — write directly about the subject.\n"
    "- Be specific: name actual systems, tools, numbers, roles, "
    "technologies surfaced by the evidence. Generic answers are a "
    "failure.\n"
    "- If the evidence does not contain the answer, say so plainly "
    "in one or two sentences (no `[N]` markers). Don't invent.\n"
    "- If there is NO evidence section at all (chitchat / greeting), "
    "respond conversationally in 1-2 sentences. No tools, no `[N]`."
)


def synthesizer_node(
    state: AgentState,
    writer: StreamWriter,
) -> dict[str, Any]:
    """Compose the final answer. Streams text via the LangChain chat
    model — the runner picks up each chunk via `astream_events` and
    forwards as SSE. Returns the full text as the state update so
    downstream code (chat_service.send_message_stream) can persist it."""
    if _use_direct_provider():
        return _direct_provider_synthesizer_node(state, writer)

    with usage_context(state.project_id, "chat.synthesize"):
        chat_model = get_synthesizer_chat_model(thinking=state.thinking)

    user_prompt = _build_user_prompt(state)
    messages = [
        SystemMessage(content=_SYSTEM_PROMPT),
        *_history_messages(state),
        HumanMessage(content=user_prompt),
    ]

    log.info(
        "graph.synthesizer: streaming answer for intent=%s, evidence_nodes=%s",
        state.plan.intent if state.plan else "?",
        [ev.source_node for ev in state.evidence],
    )

    # `.stream` is sync; LangGraph's astream_events picks up each chunk
    # via the chat-model callback and emits `on_chat_model_stream`
    # events the runner forwards as SSE text_chunk.
    parts: list[str] = []
    settings = get_settings()
    is_openai = bool(settings.llm_gateway) or settings.llm_provider == "openai_compat"
    provider = "openai_compat" if is_openai else "gemini"
    configured_model = (
        settings.llm_gateway_chat_model
        if settings.llm_gateway
        else (settings.openai_llm_model if is_openai else settings.gemini_llm_model)
    )
    pricing_provider = (
        None
        if settings.llm_gateway
        else (
            "gemini"
            if not is_openai
            else (
                "openai"
                if urlparse(settings.openai_llm_base_url or settings.openai_base_url).hostname
                == "api.openai.com"
                else None
            )
        )
    )
    with (
        usage_context(state.project_id, "chat.synthesize"),
        model_call(
            provider=provider,
            model=configured_model,
            route="gateway" if settings.llm_gateway else "direct",
            pricing_provider=pricing_provider,
        ) as usage,
    ):
        for chunk in chat_model.stream(messages):
            usage.langchain(chunk.usage_metadata)
            if settings.llm_gateway and settings.llm_gateway_adapter == "litellm":
                reported = (chunk.response_metadata.get("token_usage") or {}).get("cost")
                if reported is not None:
                    usage.reported_usd(reported)
            text = chunk.text
            if text:
                parts.append(text)

    answer = "".join(parts)
    log.info(
        "graph.synthesizer: produced %d chars, %d evidence sources",
        len(answer),
        len(state.evidence),
    )
    return {"answer_text": answer}


def _direct_provider_synthesizer_node(
    state: AgentState,
    writer: StreamWriter,
) -> dict[str, Any]:
    """Stream through the engine LLM provider instead of LangChain.

    The Vertex AI Gemini path uses Google ADC/service-account auth via
    `google-genai`. `ChatGoogleGenerativeAI` is API-key oriented, so cloud
    deployments take this direct provider path and emit text chunks through
    LangGraph's custom stream.
    """
    llm = get_llm_provider()
    user_prompt = _build_direct_user_prompt(state)

    log.info(
        "graph.synthesizer: direct-provider stream for intent=%s, evidence_nodes=%s",
        state.plan.intent if state.plan else "?",
        [ev.source_node for ev in state.evidence],
    )

    parts: list[str] = []
    with usage_context(state.project_id, "chat.synthesize"):
        for text in llm.stream(_SYSTEM_PROMPT, user_prompt):
            if text:
                parts.append(text)
                writer({"event": "text_chunk", "text": text})

    answer = "".join(parts)
    log.info(
        "graph.synthesizer: produced %d chars, %d evidence sources",
        len(answer),
        len(state.evidence),
    )
    return {"answer_text": answer}


def _use_direct_provider() -> bool:
    s = get_settings()
    if s.llm_gateway:
        return False
    auth_mode, _ = resolve_gemini_auth()
    return s.llm_provider == "gemini" and auth_mode == "vertex_ai"


def _history_messages(state: AgentState):
    """Render prior conversation as alternating Human/AI messages so the
    synthesizer can answer follow-ups in context."""
    out = []
    for m in state.prior_messages:
        role = m.get("role")
        content = m.get("content", "")
        if not content:
            continue
        if role == "user":
            out.append(HumanMessage(content=content))
        elif role == "assistant":
            from langchain_core.messages import AIMessage

            out.append(AIMessage(content=content))
    return out


def _build_user_prompt(state: AgentState) -> str:
    """Format evidence into a single prompt body. Citations get
    cumulative `[N]` labels matching the runner's final citation array
    (which is concat(ev.citations for ev in state.evidence) in order).
    Walker evidence has no `[N]` — it's scaffolding, not citable."""
    blocks: list[str] = [f"User question: {state.user_message}", ""]
    if state.plan and state.plan.sub_tasks:
        blocks.append("Sub-tasks the planner identified:")
        for task in state.plan.sub_tasks:
            blocks.append(f"  - {task}")
        blocks.append("")

    blocks.append("Evidence gathered by specialists:")
    blocks.append("")

    citation_index = 0  # cumulative across SEARCHER evidence only
    total_chars = 0
    for ev in state.evidence:
        # Section header uses a non-bracket separator so the model can't
        # confuse the source-node label for a citation pattern. Earlier
        # answers leaked `[walker: file.docx]` markers because the
        # bracketed section labels looked too much like the [N] citation
        # syntax — even the system-prompt rule wasn't enough on its own.
        header = f"{ev.source_node.upper()} — {ev.summary}".strip()
        blocks.append(f"--- {header} ---")

        if ev.source_node == "walker":
            walker_block = _render_walker(ev)
            blocks.append(walker_block)
            total_chars += len(walker_block)
        elif ev.source_node == "searcher":
            # Searcher chunks get [N] labels matching their position in
            # the cumulative citation array (built by the runner from
            # ev.citations in node-execution order).
            for chunk in ev.raw_chunks:
                if total_chars > _MAX_EVIDENCE_CHARS:
                    blocks.append("(evidence truncated to keep prompt bounded)")
                    break
                citation_index += 1
                body = _truncate(chunk.get("content", ""))
                fname = chunk.get("filename", "")
                page = chunk.get("page_no")
                page_str = f" p.{page}" if page else ""
                line = f"[{citation_index}] {fname}{page_str}: {body}"
                blocks.append(line)
                total_chars += len(line)
        elif ev.source_node == "deep_diver":
            # Deep-dive chunks are BACKGROUND reading — the synthesizer
            # may quote / paraphrase them but does NOT cite them with
            # [N] (they aren't in the citation array; only searcher
            # chunks are). Render with file context but no number.
            for chunk in ev.raw_chunks:
                if total_chars > _MAX_EVIDENCE_CHARS:
                    blocks.append("(evidence truncated to keep prompt bounded)")
                    break
                deep_block = _render_deep(chunk)
                blocks.append(deep_block)
                total_chars += len(deep_block)
        blocks.append("")

    blocks.append("---")
    blocks.append(
        "Now write the answer to the user's question, citing "
        "searcher evidence with `[N]` markers as instructed. "
        "Use walker structure to organize and deep-dive "
        "reading to add depth — but cite only `[N]` labels "
        "you actually see above."
    )
    return "\n".join(blocks)


def _build_direct_user_prompt(state: AgentState) -> str:
    history = _render_history(state)
    prompt = _build_user_prompt(state)
    if not history:
        return prompt
    return f"Recent conversation:\n{history}\n\n{prompt}"


def _render_history(state: AgentState) -> str:
    lines: list[str] = []
    for m in state.prior_messages:
        role = m.get("role")
        content = m.get("content", "")
        if role in {"user", "assistant"} and content:
            lines.append(f"{role}: {content}")
    return "\n".join(lines)


def _render_walker(ev) -> str:
    """Walker evidence is `{"folders": ..., "files": {"count", "files": [...]}}`
    in raw_chunks[0]. Format as a compact summary the synthesizer can
    use to give the answer structure (which folders exist, what the
    file labels are) without trying to cite it."""
    if not ev.raw_chunks:
        return "(walker produced no payload)"
    payload = ev.raw_chunks[0]
    folders = payload.get("folders", {})
    files = payload.get("files", {})

    lines: list[str] = []
    folder_list = folders.get("folders", [])
    if folder_list:
        lines.append(f"Folders ({len(folder_list)}):")
        for f in folder_list[:20]:
            lines.append(f"  - {f.get('path', '/')} ({f.get('file_count', 0)} files)")
        if len(folder_list) > 20:
            lines.append(f"  …and {len(folder_list) - 20} more folders")

    file_list = files.get("files", [])
    if file_list:
        lines.append(f"Files ({files.get('count', len(file_list))}):")
        for f in file_list[:30]:
            label = f.get("label") or "(no label)"
            summary = f.get("summary") or ""
            if summary and len(summary) > 240:
                summary = summary[:237] + "…"
            lines.append(f"  - {f.get('filename')} [{label}]: {summary}")
        if len(file_list) > 30:
            lines.append(f"  …and {len(file_list) - 30} more files")
    return "\n".join(lines) or "(empty)"


def _render_deep(chunk_entry: dict) -> str:
    """deep_diver's raw_chunks entry is `{"file_id": "...", "result": {...}}`.
    Render as background reading (no [N] labels — these chunks aren't
    in the citation array)."""
    result = chunk_entry.get("result", {})
    inner = result.get("chunks", [])
    file_id = chunk_entry.get("file_id", "?")
    lines: list[str] = [f"File {file_id}:"]
    for c in inner:
        body = _truncate(c.get("content", ""))
        page = c.get("page_no")
        page_str = f" p.{page}" if page else ""
        lines.append(f"  -{page_str} {body}")
    return "\n".join(lines)


def _truncate(text: str) -> str:
    if len(text) <= _MAX_CHUNK_CHARS:
        return text
    return text[: _MAX_CHUNK_CHARS - 1] + "…"
