import os
import sys

import pytest

from core.safety import (
    MAX_COMMAND_LENGTH,
    ProtectedPathError,
    Risk,
    WorkspaceEscapeError,
    classify_command,
    resolve_in_workspace,
    resolve_user_path,
)

# ── Workspace paths ────────────────────────────────────────────────────────────


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "project"
    (root / "src").mkdir(parents=True)
    return root


def test_relative_path_resolves_inside_workspace(workspace):
    assert resolve_in_workspace("src/app.py", workspace) == workspace.resolve() / "src" / "app.py"


def test_absolute_path_inside_workspace_is_allowed(workspace):
    target = workspace / "src" / "app.py"
    assert resolve_in_workspace(target, workspace) == target.resolve()


def test_workspace_root_itself_is_allowed(workspace):
    assert resolve_in_workspace(".", workspace) == workspace.resolve()


def test_dotdot_escape_is_rejected(workspace):
    with pytest.raises(WorkspaceEscapeError):
        resolve_in_workspace("../outside.txt", workspace)


def test_dotdot_hidden_inside_a_valid_path_is_rejected(workspace):
    with pytest.raises(WorkspaceEscapeError):
        resolve_in_workspace("src/../../outside.txt", workspace)


def test_absolute_path_outside_workspace_is_rejected(workspace, tmp_path):
    with pytest.raises(WorkspaceEscapeError):
        resolve_in_workspace(tmp_path / "other" / "secret.txt", workspace)


def test_sibling_with_shared_name_prefix_is_rejected(workspace):
    # "project-evil" starts with "project" but is a different folder.
    sibling = workspace.parent / "project-evil"
    sibling.mkdir()
    with pytest.raises(WorkspaceEscapeError):
        resolve_in_workspace(sibling / "x.txt", workspace)


def test_nul_byte_is_rejected(workspace):
    with pytest.raises(WorkspaceEscapeError):
        resolve_in_workspace("src/app.py\x00.txt", workspace)


def test_symlink_pointing_outside_is_rejected(workspace, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    link = workspace / "link"
    try:
        os.symlink(outside, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not available on this system")
    with pytest.raises(WorkspaceEscapeError):
        resolve_in_workspace("link/secret.txt", workspace)


# ── Command classification ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "command",
    [
        "tasklist",
        "ipconfig /all",
        "ping -n 4 example.com",
        "netstat -an",
        "systeminfo",
        "ver",
        "whoami",
        'dir "C:\\Users\\someone\\Desktop"',
        "date /t",
        "TIME /T",
    ],
)
def test_read_only_commands(command):
    verdict = classify_command(command)
    assert verdict.risk is Risk.READ_ONLY
    assert verdict.allowed
    assert not verdict.needs_approval


@pytest.mark.parametrize(
    "command",
    [
        "rm -rf /",
        "del /f /q C:\\data",
        "rd /s /q C:\\data",
        "RMDIR /S C:\\data",
        "Remove-Item -Recurse -Force C:\\data",
        "powershell Remove-Item C:\\data",
        "cmd /c rd /s /q C:\\data",
        "format D:",
        "diskpart",
        "reg delete HKCU\\Software\\x",
        "shutdown /s /t 0",
        "TaskKill /F /IM app.exe",
        "Stop-Process -Name app",
        "net user attacker pw /add",
        "del/f x.txt",
    ],
)
def test_destructive_commands_are_blocked(command):
    verdict = classify_command(command)
    assert verdict.risk is Risk.BLOCKED
    assert not verdict.allowed


@pytest.mark.parametrize(
    "command",
    [
        "dir && del x.txt",
        "dir & calc",
        "dir | findstr x",
        "dir ; calc",
        "dir > out.txt",
        "echo hi `calc`",
        "echo $(calc)",
        "dir\ncalc",
        "r^d /s /q C:\\data",
    ],
)
def test_chaining_redirection_and_escapes_are_blocked(command):
    assert classify_command(command).risk is Risk.BLOCKED


@pytest.mark.parametrize(
    "command",
    [
        "powershell -enc SQBFAFgA",
        "powershell -EncodedCommand SQBFAFgA",
        "powershell iex (something)",
        "powershell Invoke-Expression something",
        "powershell [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('x'))",
    ],
)
def test_obfuscated_or_remote_code_is_blocked(command):
    assert classify_command(command).risk is Risk.BLOCKED


@pytest.mark.parametrize("command", ["", "   ", None])
def test_empty_command_is_blocked(command):
    assert classify_command(command).risk is Risk.BLOCKED


def test_overlong_command_is_blocked():
    assert classify_command("dir " + "a" * MAX_COMMAND_LENGTH).risk is Risk.BLOCKED


def test_date_without_t_flag_needs_approval_because_it_sets_the_date():
    verdict = classify_command("date 01-01-2020")
    assert verdict.risk is Risk.MODIFYING
    assert verdict.needs_approval


def test_unknown_commands_fail_closed_to_needs_approval():
    verdict = classify_command("pip install requests")
    assert verdict.risk is Risk.MODIFYING
    assert verdict.allowed
    assert verdict.needs_approval


def test_safe_looking_program_given_by_path_is_not_trusted():
    verdict = classify_command("C:\\Users\\someone\\Downloads\\tasklist.exe")
    assert verdict.risk is Risk.MODIFYING


def test_classification_is_case_insensitive():
    assert classify_command("TASKLIST").risk is Risk.READ_ONLY
    assert classify_command("Remove-Item x").risk is Risk.BLOCKED


# ── resolve_user_path ──────────────────────────────────────────────────────────


@pytest.fixture
def home(tmp_path):
    root = tmp_path / "home"
    root.mkdir()
    return root


def test_user_path_inside_home_is_allowed(home):
    target = home / "Desktop" / "a.txt"
    assert resolve_user_path(target, home) == target.resolve()


def test_user_path_relative_is_taken_relative_to_home(home):
    assert resolve_user_path("notes/a.txt", home) == (home / "notes" / "a.txt").resolve()


@pytest.mark.parametrize("bad", ["../outside.txt", "Desktop/../../outside.txt", "\x00"])
def test_user_path_outside_home_is_refused(home, bad):
    with pytest.raises(WorkspaceEscapeError):
        resolve_user_path(bad, home)


def test_user_path_absolute_outside_home_is_refused(home, tmp_path):
    with pytest.raises(WorkspaceEscapeError):
        resolve_user_path(tmp_path / "elsewhere.txt", home)


@pytest.mark.parametrize(
    "protected",
    [
        ".ssh/authorized_keys", ".SSH/id_rsa", ".gnupg",
        ".aws/credentials", "appdata/Roaming", "AppData",
    ],
)
def test_user_path_in_protected_folders_is_refused(home, protected):
    with pytest.raises(ProtectedPathError):
        resolve_user_path(home / protected, home)


@pytest.mark.parametrize(
    "name", ["Desktop", "documents", "Downloads", "Pictures", "Music", "Videos"]
)
def test_standard_folders_cannot_be_deleted_moved_or_renamed(home, name):
    with pytest.raises(ProtectedPathError):
        resolve_user_path(home / name, home, destructive=True)
    # ...but writing into them is fine, and so is a plain write to the folder path.
    assert resolve_user_path(home / name / "a.txt", home, destructive=True)
    assert resolve_user_path(home / name, home)


def test_home_itself_cannot_be_deleted_moved_or_renamed(home):
    with pytest.raises(ProtectedPathError):
        resolve_user_path(home, home, destructive=True)


def test_other_top_level_folders_can_be_deleted(home):
    assert resolve_user_path(home / "old_stuff", home, destructive=True)


def test_protected_path_error_is_a_workspace_escape_error():
    assert issubclass(ProtectedPathError, WorkspaceEscapeError)


@pytest.mark.skipif(
    sys.platform == "win32", reason="creating symlinks needs elevated rights on Windows"
)
def test_user_path_symlink_pointing_out_of_home_is_refused(home, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (home / "link").symlink_to(outside, target_is_directory=True)
    with pytest.raises(WorkspaceEscapeError):
        resolve_user_path(home / "link" / "a.txt", home)
