"""Planner node — classifies the user's question into a typed `Plan`
that drives all downstream routing in the graph.

This is the only place in the graph where intent classification lives.
Specialists never re-judge the intent; they trust the Plan and act on
it. Adding a new question shape = add an Intent literal + an edge in
graph.py + a specialist node — no changes here unless the planner's
prompt needs an example for the new shape.

Provider: uses our existing `LLMProvider` abstraction (Gemini, openai_compat,
etc.) instead of LangChain's `ChatGoogleGenerativeAI` because the
planner is a single block-and-show JSON call — no streaming benefit, and
keeping it provider-agnostic means BYOM users get the same routing
behavior. The synthesizer (which IS streaming-heavy) uses LangChain
chat models.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from engine.providers import get_llm_provider
from engine.providers.usage_context import usage_context

from api.agents.graph.state import AgentState, Plan, Evidence

log = logging.getLogger(__name__)


_SYSTEM_PROMPT = (
    "You are a query intent classifier for a knowledge-base agent.\n\n"
    "Given the user's question and the recent conversation, output a "
    "JSON object describing how the question should be answered. "
    "Output JSON ONLY — no preamble, no markdown fences, no commentary.\n\n"
    "Schema:\n"
    "  intent: one of\n"
    '    - "specific_fact": a definitional or single-fact lookup. '
    "Examples: 'who is the project lead?', 'what version of "
    "postgres do we use?', 'what does X stand for?'.\n"
    '    - "overview": a corpus-level summary that needs evidence '
    "from many documents. Examples: 'what is this project about?', "
    "'analyze the meeting notes', 'what are the open risks?'.\n"
    '    - "deep_dive": a question about a single named document. '
    "Examples: 'what does the architecture spec say about auth?', "
    "'summarize the Q3 plan'.\n"
    '    - "comparison": comparing two or more named things. '
    "Examples: 'compare DDX and CPM', 'what's different between "
    "the v1 and v2 design?'.\n"
    '    - "follow_up": refers back to the previous turn without '
    "naming the subject. Examples: 'tell me more', 'why?', 'what "
    "about its security?'. Use ONLY when the question is grammatically "
    "incomplete without prior context.\n"
    "    - \"no_op\": chitchat or greetings ONLY (e.g. 'hi', 'thanks', "
    "'how are you'). DO NOT classify as no_op just because a similar "
    "question appears earlier in the conversation — a repeat almost "
    "always means the prior answer was unsatisfactory and the user "
    "wants fresh research. When in doubt between no_op and a research "
    "intent, pick the research intent.\n"
    '    - "continue_answer": the user asks only to finish the immediately '
    "previous interrupted answer, without adding a new question or topic. "
    "Examples: 'Continue please', 'go on', 'finish your answer'. Select this "
    "only when recoverable interrupted-answer evidence is provided below. "
    "Use the original saved evidence instead of searching again. A request "
    "that introduces new information needs a normal research intent instead.\n"
    "  sub_tasks: array of focused sub-questions; populate ONLY for "
    "overview and comparison. Empty array otherwise.\n"
    "  target_label: a single category label string when the question "
    "is scoped to one document KIND (e.g. 'Meeting Notes', 'System "
    "Architecture', 'API Reference'). Null otherwise. The walker "
    "uses this to filter list_files.\n"
    "  budget_tool_calls: integer 1-10. Tighter for specific_fact "
    "(2-3), looser for overview/comparison (5-8).\n"
    "  rationale: one short sentence explaining the choice. Used for "
    "debug logs only.\n\n"
    "Examples:\n"
    '  Q: "Who is the project lead?"\n'
    '  → {"intent": "specific_fact", "sub_tasks": [], '
    '"target_label": null, "budget_tool_calls": 3, '
    '"rationale": "single role lookup"}\n\n'
    '  Q: "Analyze last meetings, what are the current project issues?"\n'
    '  → {"intent": "overview", "sub_tasks": ["open issues", '
    '"blockers", "action items"], "target_label": "Meeting Notes", '
    '"budget_tool_calls": 6, "rationale": "corpus-level synthesis '
    'scoped to meeting notes"}\n\n'
    '  Q: "What is this project about?"\n'
    '  → {"intent": "overview", "sub_tasks": ["purpose", '
    '"users", "how it works", "key technologies"], '
    '"target_label": null, "budget_tool_calls": 6, '
    '"rationale": "corpus-level summary across all docs"}\n\n'
    '  Q: "Tell me more about its security"  (after a prior turn that named the subject)\n'
    '  → {"intent": "follow_up", "sub_tasks": [], "target_label": '
    'null, "budget_tool_calls": 3, "rationale": "refers to prior '
    'subject; needs history-aware search"}\n'
)


def planner_node(state: AgentState) -> dict[str, Any]:
    """Classify the user's question. Returns a partial state update with
    the parsed Plan. On any parse failure, falls back to specific_fact
    with a small budget so the graph still runs end-to-end."""
    llm = get_llm_provider()
    user_prompt = _build_prompt(state)

    try:
        with usage_context(state.project_id, "chat.plan"):
            raw = llm.generate(_SYSTEM_PROMPT, user_prompt)
        plan = _parse(raw)
    except Exception as e:  # noqa: BLE001 — never crash the graph on planner errors
        log.warning(
            "graph.planner: failed to parse Plan, defaulting to specific_fact: %s",
            e,
        )
        plan = Plan(
            intent="specific_fact",
            budget_tool_calls=3,
            rationale=f"planner-fallback: {type(e).__name__}",
        )

    if plan.intent == "continue_answer":
        if state.interrupted_answer is not None:
            return {
                "plan": plan,
                "evidence": [
                    Evidence(
                        source_node="continuation", citations=state.interrupted_answer.citations
                    )
                ],
            }
        plan = Plan(
            intent="follow_up", budget_tool_calls=3, rationale="no saved continuation evidence"
        )

    log.info(
        "graph.planner: intent=%s target_label=%r budget=%d rationale=%r",
        plan.intent,
        plan.target_label,
        plan.budget_tool_calls,
        plan.rationale,
    )
    return {"plan": plan}


def _build_prompt(state: AgentState) -> str:
    history_block = "\n".join(state.history_lines) if state.history_lines else "(no prior turns)"
    continuation = "No recoverable interrupted-answer evidence is available."
    if state.interrupted_answer is not None:
        interrupted = state.interrupted_answer
        continuation = (
            f"Recoverable interrupted-answer evidence is available ({len(interrupted.citations)} passages).\n"
            f"Original request: {interrupted.question}\n"
            f"Interrupted answer ending: {interrupted.partial_answer[-600:]}"
        )
    return (
        f"{continuation}\n\n"
        f"Recent conversation:\n{history_block}\n\n"
        f"User question: {state.user_message}\n\n"
        "Output JSON only."
    )


def _parse(raw: str) -> Plan:
    """Tolerant JSON parser — handles code fences, prose preambles, and
    minor schema drift the same way the summarization parser does."""
    if not raw or not raw.strip():
        raise ValueError("planner returned empty output")
    text = raw.strip()
    if text.startswith("```"):
        text = text.split("```")[1] if text.count("```") >= 2 else text
        if text.startswith("json"):
            text = text[4:]
        text = text.strip("` \n")
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match is None:
        raise ValueError(f"no JSON object in planner output: {text[:120]!r}")
    data = json.loads(match.group(0))
    return Plan.model_validate(data)
