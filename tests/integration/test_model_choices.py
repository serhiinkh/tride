"""An admin chooses the answer and decision model in Tride."""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.auth.cookie import current_user
from api.dependencies import get_model_choice_service
from api.main import create_app
from api.services import model_choice_service
from api.services.model_choice_service import (
    ModelChoiceService,
    ModelDoesNotAnswerError,
    ModelNotOfferedError,
)
from engine import chosen_models
from engine.chosen_models import with_chosen_models
from engine.config import Settings
from engine.dto import UserDTO
from engine.models import SavedModelChoice, User

LUNA, HELIUM = "openai/gpt-6-luna", "gemini/gemini-helium"
# The `no_models_chosen_by_an_admin` fixture replaces it in every test.
READ = chosen_models._read


def _settings(**values) -> Settings:
    values = {"gemini_api_key": "secret-g", "openai_api_key": "secret-o", **values}
    empty = {"vertex_ai_project": "", "gcp_project_id": "", "decision_model": ""}
    return Settings(_env_file=None, **{**empty, "base_model": "gemini-4-hydrogen", **values})


@pytest.fixture
def setup(database_url, monkeypatch):
    engine = create_engine(database_url)
    sessions = sessionmaker(engine)
    monkeypatch.setattr(chosen_models, "get_sessionmaker", lambda: sessions)
    monkeypatch.setattr(chosen_models, "_read", READ)
    asked = []

    def generate(settings):
        def answer(*_):
            asked.append(settings.base_model)
            return iter(["OK"])

        return SimpleNamespace(stream=answer)

    def decide(settings):
        def answer(_, questions):
            asked.append(settings.decision_model)
            return dict.fromkeys(questions)

        return SimpleNamespace(decide=answer)

    monkeypatch.setattr(model_choice_service, "build_llm_provider", generate)
    monkeypatch.setattr(model_choice_service, "build_decision_provider", decide)
    with sessions() as session:
        user = User(email=f"{uuid4().hex}@example.com")
        session.add(user)
        session.commit()
        yield SimpleNamespace(session=session, user=user.id, asked=asked, sessions=sessions)
        session.rollback()
        session.query(SavedModelChoice).delete()
        session.commit()
    chosen_models.read_again()
    engine.dispose()


def test_a_choice_counts_at_once_and_can_be_taken_back(setup) -> None:
    settings = _settings()
    service = ModelChoiceService(setup.session, settings)
    assert with_chosen_models(settings).base_model == "gemini-4-hydrogen"
    service.save("base", LUNA, setup.user)
    assert with_chosen_models(settings).base_model == LUNA
    assert setup.asked == [LUNA]
    base, decision = service.list()
    assert (base.chosen, base.problem, base.server_setting.model) == (
        LUNA,
        None,
        "gemini-4-hydrogen",
    )
    # Without DECISION_MODEL, decisions follow the provider of the answer model.
    assert (decision.chosen, decision.server_setting.value) == (None, LUNA)
    service.save("base", None, setup.user)
    assert with_chosen_models(settings).base_model == "gemini-4-hydrogen"
    assert setup.asked == [LUNA]


def test_decisions_can_be_turned_off(setup) -> None:
    settings = _settings()
    service = ModelChoiceService(setup.session, settings)
    service.save("decision", LUNA, setup.user)
    service.save("decision", "off", setup.user)
    assert with_chosen_models(settings).decision_model == "off"
    assert setup.asked == [LUNA]


def test_another_process_sees_the_choice_a_little_later(setup, monkeypatch) -> None:
    now = [100.0]
    monkeypatch.setattr(chosen_models, "monotonic", lambda: now[0])
    settings = _settings()
    assert with_chosen_models(settings).base_model == "gemini-4-hydrogen"
    with setup.sessions() as other:
        other.add(SavedModelChoice(role="base", model=LUNA))
        other.commit()
    assert with_chosen_models(settings).base_model == "gemini-4-hydrogen"
    now[0] += 6
    assert with_chosen_models(settings).base_model == LUNA


def test_a_model_that_does_not_answer_changes_nothing(setup, monkeypatch) -> None:
    def refuse(settings):
        raise RuntimeError("secret-o is not allowed")

    monkeypatch.setattr(model_choice_service, "build_llm_provider", refuse)
    service = ModelChoiceService(setup.session, _settings())
    with pytest.raises(ModelDoesNotAnswerError) as error:
        service.save("base", LUNA, setup.user)
    assert "secret" not in str(error.value)
    assert service.list()[0].chosen is None


@pytest.mark.parametrize(
    ("role", "model"),
    [
        ("base", "openai/some-new-model"),
        ("base", "off"),
        ("base", "openai/text-embedding-3-small"),
        ("base", "gemini/gemini-4-neon"),
        ("decision", HELIUM),
    ],
)
def test_only_offered_models_can_be_chosen(setup, role, model) -> None:
    with pytest.raises(ModelNotOfferedError):
        ModelChoiceService(setup.session, _settings()).save(role, model, setup.user)
    assert setup.asked == []


def test_only_providers_with_a_key_are_offered(setup) -> None:
    service = ModelChoiceService(setup.session, _settings(openai_api_key=""))
    base, decision = service.list()
    assert {option.provider for option in base.options} == {"gemini"}
    assert {option.provider for option in decision.options} == {"gemini", None}
    with pytest.raises(ModelNotOfferedError):
        service.save("base", LUNA, setup.user)


def test_the_server_setting_counts_when_the_key_is_gone(setup) -> None:
    ModelChoiceService(setup.session, _settings()).save("base", LUNA, setup.user)
    settings = _settings(openai_api_key="")
    assert with_chosen_models(settings).base_model == "gemini-4-hydrogen"
    assert ModelChoiceService(setup.session, settings).list()[0].problem == "no_key"


def test_a_gateway_decides_alone(setup) -> None:
    ModelChoiceService(setup.session, _settings()).save("base", LUNA, setup.user)
    settings = _settings().model_copy(update={"llm_gateway": "https://gateway.example.com/v1"})
    service = ModelChoiceService(setup.session, settings)
    assert service.list() == []
    assert with_chosen_models(settings) is settings
    with pytest.raises(ModelNotOfferedError):
        service.save("base", LUNA, setup.user)


@pytest.mark.parametrize("is_admin", [True, False])
def test_only_admins_choose_and_no_key_is_shown(setup, is_admin) -> None:
    app = create_app()
    user = UserDTO.model_construct(id=setup.user, is_admin=is_admin)
    app.dependency_overrides[current_user] = lambda: user
    app.dependency_overrides[get_model_choice_service] = lambda: ModelChoiceService(
        setup.session, _settings()
    )
    client = TestClient(app)
    saved = client.put("/v1/admin/model-choices/base", json={"model": LUNA})
    read = client.get("/v1/admin/model-choices")
    if not is_admin:
        assert (saved.status_code, read.status_code, setup.asked) == (403, 403, [])
        return
    assert saved.status_code == 200 and read.json()[0]["chosen"] == LUNA
    assert "secret" not in saved.text + read.text
    assert client.put("/v1/admin/model-choices/base", json={"model": "x"}).status_code == 422
    assert client.put("/v1/admin/model-choices/embedding", json={"model": LUNA}).status_code == 422
