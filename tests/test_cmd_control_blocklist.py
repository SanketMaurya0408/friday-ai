"""Characterization tests for the blocklist that cmd_control uses today.

The first group pins behaviour that works. The second group documents known bypasses as
strict xfails: each one is a command the current blocklist lets through. When a gap is
fixed the test starts passing, strict mode fails the run, and the marker gets removed.
core/safety.py is the replacement design that closes these gaps.
"""

import pytest

from actions.cmd_control import _is_safe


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
def test_known_destructive_commands_are_blocked(command):
    safe, reason = _is_safe(command)
    assert safe is False
    assert reason.startswith("Blocked pattern")


@pytest.mark.parametrize("command", ["tasklist", "ipconfig /all", "ping -n 4 example.com"])
def test_ordinary_read_only_commands_pass(command):
    assert _is_safe(command) == (True, "OK")


@pytest.mark.xfail(strict=True, reason="rd is the short form of rmdir and is not in the blocklist")
def test_rd_recursive_delete_is_blocked():
    assert _is_safe("rd /s /q C:\\x")[0] is False


@pytest.mark.xfail(strict=True, reason="PowerShell Remove-Item is not in the blocklist")
def test_powershell_remove_item_is_blocked():
    assert _is_safe("powershell Remove-Item -Recurse -Force C:\\x")[0] is False


@pytest.mark.xfail(strict=True, reason="encoded PowerShell commands are not in the blocklist")
def test_encoded_powershell_is_blocked():
    assert _is_safe("powershell -enc SQBFAFgA")[0] is False


@pytest.mark.xfail(strict=True, reason="command chaining is not checked, only the blocklist words")
def test_chained_commands_are_blocked():
    assert _is_safe("dir & calc")[0] is False
