from types import SimpleNamespace

import pytest

from core import gemini


class FakeModels:
    def __init__(self, text="hello"):
        self.text = text
        self.calls = []

    def generate_content(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(text=self.text, candidates=["c1"])


class FakeClient:
    def __init__(self, models):
        self.models = models


@pytest.fixture
def fake(monkeypatch):
    models = FakeModels()
    created = []

    def factory(api_key):
        created.append(api_key)
        return FakeClient(models)

    monkeypatch.setattr(gemini, "_client_factory", factory)
    monkeypatch.setattr(gemini, "_api_key", None)
    models.created = created
    return models


def test_generate_content_sends_model_prompt_and_returns_text(fake):
    gemini.configure(api_key="key-123")
    response = gemini.GenerativeModel("gemini-2.5-flash").generate_content("say hi")

    assert response.text == "hello"
    assert fake.created == ["key-123"]
    (call,) = fake.calls
    assert call == {"model": "gemini-2.5-flash", "contents": "say hi", "config": None}


def test_system_instruction_is_sent_in_config(fake):
    gemini.configure(api_key="k")
    model = gemini.GenerativeModel("m", system_instruction="Be brief.")
    model.generate_content("q")
    assert fake.calls[0]["config"] == {"system_instruction": "Be brief."}


def test_generation_config_is_merged_with_per_call_override(fake):
    gemini.configure(api_key="k")
    model = gemini.GenerativeModel(
        "m", generation_config={"temperature": 0.2, "max_output_tokens": 100}
    )
    model.generate_content("q", generation_config={"temperature": 0.9})
    assert fake.calls[0]["config"] == {"temperature": 0.9, "max_output_tokens": 100}


def test_model_name_keyword_is_accepted(fake):
    gemini.configure(api_key="k")
    gemini.GenerativeModel(model_name="gemini-2.5-flash-lite").generate_content("q")
    assert fake.calls[0]["model"] == "gemini-2.5-flash-lite"


def test_missing_api_key_raises_a_clear_error(fake):
    with pytest.raises(RuntimeError, match="API key"):
        gemini.GenerativeModel("m").generate_content("q")
    assert fake.calls == []


def test_empty_or_blocked_response_raises_instead_of_returning_none(fake):
    fake.text = None
    gemini.configure(api_key="k")
    response = gemini.GenerativeModel("m").generate_content("q")
    with pytest.raises(ValueError, match="no text"):
        _ = response.text


def test_other_response_attributes_pass_through(fake):
    gemini.configure(api_key="k")
    response = gemini.GenerativeModel("m").generate_content("q")
    assert response.candidates == ["c1"]


def test_configure_can_change_the_key(fake):
    gemini.configure(api_key="first")
    gemini.configure(api_key="second")
    gemini.GenerativeModel("m").generate_content("q")
    assert fake.created == ["second"]
