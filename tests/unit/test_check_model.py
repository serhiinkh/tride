import pytest
from api.commands import check_model

from engine.providers import registry
from engine.providers.gemini import GeminiEmbedding


class Model:
    def __init__(self, answer: str = "OK", error: Exception | None = None) -> None:
        self.answer, self.error = answer, error

    def generate(self, system: str, user: str) -> str:
        if self.error:
            raise self.error
        return self.answer

    def embed(self, texts: list[str]) -> list[list[float]]:
        if self.error:
            raise self.error
        return [[0.1] for _ in texts]


def use(monkeypatch: pytest.MonkeyPatch, llm: Model, embedding: Model) -> None:
    monkeypatch.setattr(check_model, "get_llm_provider", lambda: llm)
    monkeypatch.setattr(check_model, "build_embedding_provider", lambda dim: embedding)


def test_answers_from_both_models_pass(monkeypatch, capsys) -> None:
    use(monkeypatch, Model(), Model())
    check_model.main()
    assert "Both models answered." in capsys.readouterr().out


def test_every_problem_is_named_without_the_error_text(monkeypatch, capsys) -> None:
    broken = Model(error=ConnectionError("https://example.com?key=secret"))
    use(monkeypatch, broken, broken)
    with pytest.raises(SystemExit) as stopped:
        check_model.main()
    assert stopped.value.code == 1
    shown = capsys.readouterr().err
    assert "language model did not answer: ConnectionError" in shown
    assert "embedding model did not answer: ConnectionError" in shown
    assert "secret" not in shown


def test_an_empty_answer_is_a_problem(monkeypatch) -> None:
    use(monkeypatch, Model(answer=" "), Model())
    assert check_model.check_model() == ["The language model gave an empty answer."]


def test_the_check_needs_no_database(monkeypatch) -> None:
    """The job in Google Cloud has no access to it."""

    def no_database():
        raise RuntimeError("no database")

    monkeypatch.setattr(registry, "get_sessionmaker", no_database)
    monkeypatch.setattr(check_model, "get_llm_provider", lambda: Model())
    monkeypatch.setattr(GeminiEmbedding, "embed", lambda self, texts: [[0.1] * self.dim])
    assert check_model.check_model() == []
