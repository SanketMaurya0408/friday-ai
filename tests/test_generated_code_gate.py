"""Model-written Python only runs if config/settings.json opts in (default: off).

Gemini and subprocess are replaced by fakes, so nothing is generated or executed for real.
"""

import json
from types import SimpleNamespace

import pytest

from agent import executor
from core import gemini
from memory import config_manager


@pytest.fixture
def settings(tmp_path, monkeypatch):
    """Point the settings file at a temporary path; returns a function that writes it."""
    path = tmp_path / "settings.json"
    monkeypatch.setattr(config_manager, "SETTINGS_FILE", path)

    def write(content):
        text = content if isinstance(content, str) else json.dumps(content)
        path.write_text(text, encoding="utf-8")

    return write


@pytest.fixture
def fakes(monkeypatch):
    """Fake Gemini and subprocess; records what would have run."""
    record = {"generated": 0, "ran": []}

    class FakeModel:
        def __init__(self, *args, **kwargs):
            pass

        def generate_content(self, *args, **kwargs):
            record["generated"] += 1
            return SimpleNamespace(text="print('ok')")

    monkeypatch.setattr(gemini, "configure", lambda api_key: None)
    monkeypatch.setattr(gemini, "GenerativeModel", FakeModel)
    monkeypatch.setattr(executor, "_get_api_key", lambda: "test-key")

    def fake_run(cmd, **kwargs):
        record["ran"].append(cmd)
        return SimpleNamespace(returncode=0, stdout="ok", stderr="")

    monkeypatch.setattr(executor.subprocess, "run", fake_run)
    return record


# ── the setting ────────────────────────────────────────────────────────────────


def test_generated_code_is_off_when_there_is_no_settings_file(settings):
    assert executor.generated_code_allowed() is False


@pytest.mark.parametrize(
    "content",
    [
        {"allow_generated_code": False},
        {"allow_generated_code": "true"},  # a string is not JSON true
        {"allow_generated_code": 1},
        {"something_else": True},
        "not json {",
        "[true]",
        "",
    ],
)
def test_anything_but_json_true_keeps_it_off(settings, content):
    settings(content)
    assert executor.generated_code_allowed() is False


def test_only_json_true_turns_it_on(settings):
    settings({"allow_generated_code": True})
    assert executor.generated_code_allowed() is True


def test_example_settings_file_ships_with_it_off():
    example = config_manager.CONFIG_DIR / "settings.example.json"
    assert json.loads(example.read_text(encoding="utf-8")) == {"allow_generated_code": False}


# ── the gate ───────────────────────────────────────────────────────────────────


def test_disabled_nothing_is_generated_or_run(settings, fakes):
    with pytest.raises(executor.GeneratedCodeDisabled, match="config/settings.json"):
        executor._run_generated_code("delete everything")
    assert fakes == {"generated": 0, "ran": []}


def test_enabled_generated_code_runs_once(settings, fakes):
    settings({"allow_generated_code": True})
    assert executor._run_generated_code("print ok") == "ok"
    assert fakes["generated"] == 1
    assert len(fakes["ran"]) == 1


@pytest.mark.parametrize("tool", ["generated_code", "no_such_tool", "ope_app"])
def test_every_route_into_the_runner_is_gated(settings, fakes, tool):
    """The explicit tool, a hallucinated tool name and a typo all fall back to the runner."""
    with pytest.raises(executor.GeneratedCodeDisabled):
        executor._call_tool(tool, {"description": "do something"}, None)
    assert fakes == {"generated": 0, "ran": []}


def test_fix_generator_fallback_step_is_gated(settings, fakes):
    fallback = {"tool": "generated_code", "parameters": {"description": "retry differently"}}
    with pytest.raises(executor.GeneratedCodeDisabled):
        executor._call_tool(fallback["tool"], fallback["parameters"], None)


# ── the executor loop ──────────────────────────────────────────────────────────


def test_a_step_without_a_tool_goes_straight_to_a_replan(settings, fakes, monkeypatch):
    """A missing tool key defaults to generated_code. While that is off, the task is
    replanned once, with no retries and no error analysis, and the user is told once."""
    plan = {"steps": [{"step": 1, "description": "do a thing",
                       "parameters": {"description": "do a thing"}}]}
    replans = []
    spoken = []

    monkeypatch.setattr(executor, "create_plan", lambda goal: plan)
    monkeypatch.setattr(
        executor, "replan",
        lambda goal, done, failed, error: replans.append(error) or {"steps": []},
    )

    def fail_if_called(*args, **kwargs):
        raise AssertionError("analyze_error must not run for a disabled feature")

    monkeypatch.setattr(executor, "analyze_error", fail_if_called)

    result = executor.AgentExecutor().execute("do a thing", speak=spoken.append)

    assert len(replans) == 1
    assert "allow_generated_code" in replans[0]
    assert "couldn't create a valid plan" in result
    assert sum("turned off" in line for line in spoken) == 1
    assert fakes == {"generated": 0, "ran": []}
