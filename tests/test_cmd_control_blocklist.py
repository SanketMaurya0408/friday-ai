"""Tests for the command blocklist and the cmd_control flow.

``_is_safe`` has two modes. The default checks only the hand-written blocklist, which is
what the built-in command templates (some use pipes and PowerShell) are checked against.
``strict=True`` adds core.safety.classify_command and is applied to every command that
comes from the model or from the ``command`` parameter.
"""

import pytest

from actions import cmd_control as module
from actions.cmd_control import _find_hardcoded, _is_safe, cmd_control

# ── _is_safe ───────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "command",
    [
        "rm -rf /",
        "del /f /q C:\\x",
        "rmdir /s C:\\x",
        "format C:",
        "shutdown /s",
        "taskkill /f /im a.exe",
    ],
)
def test_known_destructive_commands_are_blocked_in_both_modes(command):
    for strict in (False, True):
        safe, reason = _is_safe(command, strict=strict)
        assert safe is False
        assert reason.startswith("Blocked")


@pytest.mark.parametrize("command", ["tasklist", "ipconfig /all", "ping -n 4 example.com"])
def test_ordinary_read_only_commands_pass_in_both_modes(command):
    assert _is_safe(command) == (True, "OK")
    assert _is_safe(command, strict=True) == (True, "OK")


@pytest.mark.parametrize(
    "command",
    [
        "rd /s /q C:\\x",
        "powershell Remove-Item -Recurse -Force C:\\x",
        "powershell -enc SQBFAFgA",
        "dir & calc",
    ],
)
def test_commands_the_plain_blocklist_misses_are_blocked_in_strict_mode(command):
    assert _is_safe(command, strict=True)[0] is False


def test_plain_mode_still_accepts_the_built_in_powershell_pipeline():
    command = (
        'powershell "Get-ChildItem C:\\ -Recurse | Sort-Object Length -Descending '
        '| Select-Object -First 10 FullName,Length"'
    )
    assert _is_safe(command) == (True, "OK")


# ── cmd_control flow (process calls are mocked) ────────────────────────────────


@pytest.fixture
def calls(monkeypatch):
    record = {"silent": [], "terminal": [], "popen": [], "gemini": []}

    def fake_silent(command, timeout=20):
        record["silent"].append(command)
        return "fake output"

    monkeypatch.setattr(module, "_run_silent", fake_silent)
    monkeypatch.setattr(
        module, "_show_in_terminal", lambda command, output: record["terminal"].append(
            (command, output)
        )
    )
    monkeypatch.setattr(module.subprocess, "Popen", lambda *a, **k: record["popen"].append(a))
    return record


def test_visible_command_runs_exactly_once_and_output_is_shown(calls):
    result = cmd_control({"command": "ipconfig /all", "visible": True})

    assert calls["silent"] == ["ipconfig /all"]  # was run twice before the fix
    assert calls["terminal"] == [("ipconfig /all", "fake output")]
    assert "fake output" in result


def test_invisible_command_runs_once_without_a_terminal(calls):
    result = cmd_control({"command": "ipconfig /all", "visible": False})

    assert calls["silent"] == ["ipconfig /all"]
    assert calls["terminal"] == []
    assert result == "fake output"


def test_model_supplied_chained_command_is_refused_and_never_run(calls):
    result = cmd_control({"command": "dir & calc"})

    assert result.startswith("Blocked for safety")
    assert calls["silent"] == []
    assert calls["terminal"] == []


def test_gemini_generated_destructive_command_is_refused(calls, monkeypatch):
    monkeypatch.setattr(module, "_find_hardcoded", lambda task: None)
    monkeypatch.setattr(module, "_ask_gemini", lambda task: "rd /s /q C:\\Users")

    result = cmd_control({"task": "clean up my computer"})

    assert result.startswith("Blocked for safety")
    assert calls["silent"] == []


def test_built_in_template_command_is_trusted_and_runs(calls):
    result = cmd_control({"task": "show running processes", "visible": False})

    assert calls["silent"] == ["tasklist /fo table"]
    assert result == "fake output"


# ── Hardcoded notepad commands ─────────────────────────────────────────────────


def test_notepad_filename_is_opened_from_the_desktop():
    command = _find_hardcoded("open notes.txt")
    assert command.startswith('notepad "')
    assert command.endswith('notes.txt"')


def test_notepad_filename_with_shell_characters_is_ignored():
    assert _find_hardcoded("open notepad a&calc.txt") == "notepad"
