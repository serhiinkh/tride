"""The fixed list of document kinds.

The labeling step picks one of these and search filters use the same names. A
free choice would let the two drift apart, so a filter could match nothing.
"""

from typing import Any, Literal, get_args

DocumentKind = Literal[
    "meeting_notes",
    "transcript",
    "decision",
    "incident",
    "log",
    "plan",
    "specification",
    "report",
    "policy",
    "contract",
    "guide",
    "resume",
    "email_thread",
    "ticket_export",
    "spreadsheet",
    "reference",
]
DOCUMENT_KINDS: tuple[str, ...] = get_args(DocumentKind)
UNKNOWN_KIND = "unknown"

KIND_GUIDE = (
    "meeting_notes: notes or minutes of a meeting or standup. "
    "transcript: word-for-word record of a conversation. "
    "decision: a record made to document a decision. "
    "incident: an incident report or postmortem. "
    "log: a running record with dated entries, such as a maintenance log or journal. "
    "plan: a project plan, charter, roadmap or budget for the future. "
    "specification: requirements, design or architecture. "
    "report: results, status, financials, research findings or an assessment. "
    "policy: rules people must follow. "
    "contract: an agreement with another party. "
    "guide: how-to, runbook or onboarding. "
    "resume: a person's CV. "
    "email_thread, ticket_export, spreadsheet: exported material of that form "
    "when no kind above fits. "
    "reference: facts to look up, such as a glossary, organisation chart or vendor profile."
)

_ALIASES = {
    "adr": "decision",
    "decision_record": "decision",
    "incident_report": "incident",
    "postmortem": "incident",
    "post_mortem": "incident",
    "meeting_minutes": "meeting_notes",
    "minutes": "meeting_notes",
    "journal": "log",
    "spec": "specification",
    "requirements": "specification",
    "runbook": "guide",
    "agreement": "contract",
    "cv": "resume",
}


def normalize_kind(value: Any) -> str | None:
    """A kind from the list, `unknown` for anything else, None when missing."""
    if value is None:
        return None
    text = "_".join(str(value).strip().lower().replace("-", " ").split())
    if not text:
        return None
    text = _ALIASES.get(text, text)
    return text if text in DOCUMENT_KINDS else UNKNOWN_KIND
