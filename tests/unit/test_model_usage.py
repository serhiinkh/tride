from __future__ import annotations

import json
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from langchain_core.messages import AIMessageChunk
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from tenacity import stop_after_attempt, wait_none

from api.agents.graph import synthesizer
from engine.config import Settings
from engine.logging import CloudLoggingFormatter
from engine.models.model_usage import ModelUsage
from engine.providers import usage
from engine.providers.gemini import GeminiLLM
from engine.providers.openai_compat import OpenAICompatLLM
from engine.providers.pricing import estimate_cost
from engine.providers.usage import CallUsage, model_call, persist_usage as real_persist_usage
from engine.providers.usage_context import usage_context


@pytest.fixture
def records(monkeypatch):
    captured = []
    monkeypatch.setattr(usage, "persist_usage", lambda values: captured.append(values))
    return captured


def test_gemini_snapshots_include_reasoning_and_server_tool_input_once():
    counts = CallUsage()
    snapshot = {
        "prompt_token_count": 100,
        "tool_use_prompt_token_count": 5,
        "candidates_token_count": 10,
        "thoughts_token_count": 20,
        "total_token_count": 135,
        "cached_content_token_count": 40,
    }
    counts.gemini(snapshot)
    counts.gemini(snapshot)
    assert (counts.input_tokens, counts.output_tokens, counts.total_tokens) == (105, 30, 135)
    assert counts.cached_input_tokens == 40
    assert counts.reasoning_tokens == 20


def test_openai_reasoning_is_already_in_completion_total():
    counts = CallUsage()
    counts.openai(
        {
            "prompt_tokens": 100,
            "completion_tokens": 30,
            "total_tokens": 130,
            "prompt_tokens_details": {"cached_tokens": 20},
            "completion_tokens_details": {"reasoning_tokens": 15},
            "cost": 0.02,
        },
        reported_usd=True,
    )
    assert counts.output_tokens == 30
    assert counts.reasoning_tokens == 15
    assert counts.reported_cost_usd == Decimal("0.02")
    other = CallUsage()
    other.openai({"cost": 0.02})
    assert other.reported_cost_usd is None


def test_langchain_deltas_include_input_corrections():
    counts = CallUsage()
    counts.langchain({"input_tokens": 100, "output_tokens": 5, "total_tokens": 105})
    counts.langchain(
        {
            "input_tokens": -10,
            "output_tokens": 7,
            "total_tokens": -3,
            "output_token_details": {"reasoning": 4},
        }
    )
    assert (counts.input_tokens, counts.output_tokens, counts.total_tokens) == (90, 12, 102)
    assert counts.reasoning_tokens == 4


def test_absent_usage_is_unavailable_not_zero(records):
    with model_call(provider="gemini", model="gemini-4-hydrogen", pricing_provider="gemini"):
        pass
    assert records[0]["input_tokens"] is None
    assert records[0]["output_tokens"] is None
    assert records[0]["total_tokens"] is None
    assert records[0]["estimated_cost_usd"] is None


def test_embedding_usage_has_no_output_tokens(records):
    with model_call(
        provider="gemini", model="gemini-embedding-001", kind="embedding", pricing_provider="gemini"
    ) as call:
        call.gemini({"prompt_token_count": 1000, "total_token_count": 1000}, embedding=True)
    row = records[0]
    assert row["output_tokens"] == 0
    assert row["estimated_cost_usd"] == Decimal("0.00015")


def test_nonstandard_gemini_tier_has_no_standard_price_estimate(records):
    with model_call(
        provider="gemini", model="gemini-4-hydrogen", pricing_provider="gemini"
    ) as call:
        call.gemini(
            {
                "prompt_token_count": 100,
                "candidates_token_count": 10,
                "traffic_type": "PROVISIONED_THROUGHPUT",
            }
        )
    assert records[0]["input_tokens"] == 100
    assert records[0]["estimated_cost_usd"] is None


def test_price_estimates_and_cache_discount():
    stamp = datetime(2026, 12, 20, tzinfo=timezone.utc)
    assert estimate_cost("gemini", "gemini-4-hydrogen", stamp, 100, 30, 40) == Decimal("0.000318")
    assert estimate_cost(
        "vertex_ai", "gemini-4-hydrogen", stamp, 100, 30, 40, location="us"
    ) == Decimal("0.0003498")
    assert estimate_cost("gemini", "unknown", stamp, 100, 30, None) is None
    assert estimate_cost(None, "gpt-4o-mini", stamp, 100, 30, None) is None
    assert estimate_cost("gemini", "gemini-4-hydrogen", stamp, 100, None, None) is None
    assert estimate_cost("gemini", "gemini-4-hydrogen", stamp, 100, 30, 200) is None


def test_gemini_4_input_costs_more_when_cache_writes_are_billed():
    before = datetime(2027, 1, 11, 23, 59, tzinfo=timezone.utc)
    after = datetime(2027, 1, 12, tzinfo=timezone.utc)
    tokens = (100, 30, 40)
    hydrogen = ("gemini", "gemini-4-hydrogen")
    assert estimate_cost(*hydrogen, before, *tokens) == Decimal("0.000318")
    assert estimate_cost(*hydrogen, after, *tokens) == Decimal("0.0003405")
    assert estimate_cost(
        "vertex_ai", "gemini-4-hydrogen", after, *tokens, location="us"
    ) == Decimal("0.00037455")
    for other in (("gemini", "gemini-3.5-flash-lite"), ("openai", "gpt-6-luna")):
        assert estimate_cost(*other, after, *tokens) == estimate_cost(*other, before, *tokens)


def test_context_and_structured_logs_are_content_free(records, monkeypatch, caplog):
    project = uuid4()
    monkeypatch.setattr(usage, "get_settings", lambda: SimpleNamespace(log_format="json"))
    caplog.set_level("INFO", logger=usage.__name__)
    with usage_context(project, "chat.plan"):
        with pytest.raises(ValueError):
            with model_call(provider="gemini", model="model"):
                raise ValueError("PRIVATE_PROMPT SECRET_CREDENTIAL")
    row = records[0]
    assert row["status"] == "error" and row["error_type"] == "ValueError"
    assert row["project_id"] == project and row["operation"] == "chat.plan"
    entry = next(r for r in caplog.records if hasattr(r, "model_usage"))
    payload = json.loads(CloudLoggingFormatter().format(entry))["model_usage"]
    assert payload["stored"] is True
    assert payload["project_id"] == str(project)
    assert "PRIVATE_PROMPT" not in json.dumps(payload)
    assert "SECRET_CREDENTIAL" not in caplog.text
    with model_call(provider="gemini", model="model"):
        pass
    assert records[-1]["project_id"] is None


def test_recording_failure_keeps_result_and_original_error(monkeypatch, caplog):
    def fail(_):
        raise RuntimeError("secret db URL")

    monkeypatch.setattr(usage, "persist_usage", fail)
    caplog.set_level("INFO", logger=usage.__name__)
    with model_call(provider="gemini", model="model"):
        result = "normal result"
    assert result == "normal result"
    assert any(
        r.model_usage["stored"] is False for r in caplog.records if hasattr(r, "model_usage")
    )
    with pytest.raises(ValueError, match="original"):
        with model_call(provider="gemini", model="model"):
            raise ValueError("original")
    assert "secret db URL" not in caplog.text


def test_gemini_retry_records_each_provider_attempt(records):
    calls = []

    def generate(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise RuntimeError("private provider error")
        return SimpleNamespace(
            text="answer",
            usage_metadata={
                "prompt_token_count": 10,
                "candidates_token_count": 2,
                "total_token_count": 12,
            },
        )

    provider = GeminiLLM(api_key="secret", model="gemini-4-hydrogen")
    provider._client = SimpleNamespace(models=SimpleNamespace(generate_content=generate))
    generate_attempts = provider.generate.retry_with(stop=stop_after_attempt(2), wait=wait_none())
    assert generate_attempts(provider, "system", "private user text") == "answer"
    assert [r["status"] for r in records] == ["error", "success"]
    assert records[0]["id"] != records[1]["id"]
    assert records[1]["total_tokens"] == 12


def test_openai_stream_records_final_usage_only_chunk(records):
    chunks = [
        SimpleNamespace(
            choices=[SimpleNamespace(delta=SimpleNamespace(content="hello"))], usage=None
        ),
        SimpleNamespace(
            choices=[], usage={"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12}
        ),
    ]
    provider = OpenAICompatLLM(
        api_key="secret", base_url="https://api.openai.com/v1", model="gpt-4o-mini"
    )
    provider._client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kwargs: iter(chunks)))
    )
    assert list(provider.stream("system", "private text")) == ["hello"]
    assert len(records) == 1 and records[0]["total_tokens"] == 12
    assert records[0]["estimated_cost_usd"] == Decimal("0.0000027")


def test_interrupted_stream_is_cancelled_with_unavailable_totals(records):
    def stream(**kwargs):
        yield SimpleNamespace(text="first", usage_metadata=None)
        yield SimpleNamespace(text="second", usage_metadata=None)

    provider = GeminiLLM(api_key="secret", model="gemini-4-hydrogen")
    provider._client = SimpleNamespace(models=SimpleNamespace(generate_content_stream=stream))
    result = provider.stream("system", "private user text")
    assert next(result) == "first"
    result.close()
    assert len(records) == 1
    assert records[0]["status"] == "cancelled"
    assert records[0]["total_tokens"] is None
    assert records[0]["estimated_cost_usd"] is None


def test_usage_commits_in_its_own_transaction(records, monkeypatch, tmp_path):
    engine = create_engine("sqlite:///" + str(tmp_path / "usage.db"))
    ModelUsage.__table__.create(engine)
    factory = sessionmaker(engine)
    monkeypatch.setattr(usage, "get_sessionmaker", lambda: factory)
    with usage_context(uuid4(), "document.embed"):
        with model_call(
            provider="gemini",
            model="gemini-embedding-001",
            kind="embedding",
            pricing_provider="gemini",
        ) as call:
            call.gemini({"prompt_token_count": 5}, embedding=True)
    real_persist_usage(records[0])
    with factory() as session:
        stored = session.scalar(select(ModelUsage))
        assert stored.total_tokens == 5 and stored.operation == "document.embed"
    engine.dispose()


@pytest.mark.parametrize(
    "content",
    ["hi", [{"type": "reasoning", "reasoning": "private"}, {"type": "text", "text": "hi"}]],
)
def test_synthesizer_tracks_langchain_deltas_once(records, monkeypatch, content):
    state = SimpleNamespace(thinking=False, project_id=uuid4(), plan=None, evidence=[])
    settings = Settings(_env_file=None)
    monkeypatch.setattr(synthesizer, "get_settings", lambda: settings)
    monkeypatch.setattr(synthesizer, "_use_direct_provider", lambda: False)
    monkeypatch.setattr(synthesizer, "_build_user_prompt", lambda s: "synthetic")
    monkeypatch.setattr(synthesizer, "_history_messages", lambda s: [])
    chunks = [
        AIMessageChunk(
            content=content,
            usage_metadata={"input_tokens": 10, "output_tokens": 1, "total_tokens": 11},
        ),
        AIMessageChunk(
            content="", usage_metadata={"input_tokens": 0, "output_tokens": 2, "total_tokens": 2}
        ),
    ]
    monkeypatch.setattr(
        synthesizer,
        "get_synthesizer_chat_model",
        lambda **kwargs: SimpleNamespace(stream=lambda messages: iter(chunks)),
    )
    result = synthesizer.synthesizer_node(state, lambda _: None)
    assert result["answer_text"] == "hi"
    assert len(records) == 1 and records[0]["total_tokens"] == 13
    assert records[0]["project_id"] == state.project_id
    assert records[0]["operation"] == "chat.synthesize"
