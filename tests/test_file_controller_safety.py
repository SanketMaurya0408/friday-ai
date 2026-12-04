"""The file tools only change things inside the user's home folder.

Every test runs against a throwaway fake home folder; ``Path.home`` is patched and
``send2trash`` is replaced by a recorder, so nothing real is touched or sent to a
Recycle Bin.
"""

import sys
from pathlib import Path

import pytest

from actions import file_controller as fc


@pytest.fixture
def home(tmp_path, monkeypatch):
    root = tmp_path / "home"
    for name in ("Desktop", "Documents", "Downloads", ".ssh", "AppData"):
        (root / name).mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: root))
    return root


@pytest.fixture
def outside(tmp_path):
    folder = tmp_path / "outside"
    folder.mkdir()
    return folder


@pytest.fixture
def trash(monkeypatch):
    """Replace send2trash with a recorder that also removes the file."""
    sent = []

    class FakeSend2Trash:
        @staticmethod
        def send2trash(path):
            sent.append(Path(path))
            target = Path(path)
            target.unlink() if target.is_file() else target.rmdir()

    monkeypatch.setitem(sys.modules, "send2trash", FakeSend2Trash)
    return sent


def blocked(result: str) -> bool:
    return result.startswith("Blocked for safety")


# ── create_file / write_file / create_folder ───────────────────────────────────


def test_create_file_inside_home_works(home):
    result = fc.create_file(str(home / "Desktop" / "a.txt"), "hi")
    assert result == "File created: a.txt"
    assert (home / "Desktop" / "a.txt").read_text(encoding="utf-8") == "hi"


def test_create_file_outside_home_is_blocked(home, outside):
    result = fc.create_file(str(outside / "evil.txt"), "x")
    assert blocked(result)
    assert not (outside / "evil.txt").exists()


def test_create_file_with_dotdot_escape_is_blocked(home, outside):
    result = fc.create_file(str(home / "Desktop" / ".." / ".." / "outside" / "evil.txt"), "x")
    assert blocked(result)
    assert not (outside / "evil.txt").exists()


def test_relative_path_lands_in_home_not_the_working_directory(home, monkeypatch, outside):
    monkeypatch.chdir(outside)
    fc.create_file("note.txt", "x")
    assert (home / "note.txt").exists()
    assert not (outside / "note.txt").exists()


@pytest.mark.parametrize("target", [".ssh/authorized_keys", "AppData/Roaming/Startup/run.bat"])
def test_write_file_in_protected_folders_is_blocked(home, target):
    result = fc.write_file(str(home / target), "x")
    assert blocked(result)
    assert not (home / target).exists()


def test_write_file_can_append(home):
    path = str(home / "Documents" / "log.txt")
    fc.write_file(path, "a")
    fc.write_file(path, "b", append=True)
    assert (home / "Documents" / "log.txt").read_text(encoding="utf-8") == "ab"


def test_create_folder_outside_home_is_blocked(home, outside):
    assert blocked(fc.create_folder(str(outside / "newdir")))
    assert not (outside / "newdir").exists()


def test_create_folder_inside_home_works(home):
    fc.create_folder(str(home / "Documents" / "proj"))
    assert (home / "Documents" / "proj").is_dir()


# ── delete_file ────────────────────────────────────────────────────────────────


def test_delete_sends_a_file_to_the_recycle_bin(home, trash):
    target = home / "Documents" / "old.txt"
    target.write_text("x", encoding="utf-8")
    assert fc.delete_file(str(target)) == "Moved to Recycle Bin: old.txt"
    assert trash == [target.resolve()]


@pytest.mark.parametrize("name", ["Documents", "Desktop", "Downloads"])
def test_delete_refuses_the_standard_folders_themselves(home, trash, name):
    result = fc.delete_file(str(home / name))
    assert blocked(result)
    assert trash == []
    assert (home / name).is_dir()


def test_delete_refuses_the_home_folder(home, trash):
    assert blocked(fc.delete_file(str(home)))
    assert trash == []


def test_delete_outside_home_is_blocked(home, trash, outside):
    victim = outside / "keep.txt"
    victim.write_text("x", encoding="utf-8")
    assert blocked(fc.delete_file(str(victim)))
    assert trash == []
    assert victim.exists()


def test_delete_in_protected_folder_is_blocked(home, trash):
    key = home / ".ssh" / "id_rsa"
    key.write_text("secret", encoding="utf-8")
    assert blocked(fc.delete_file(str(key)))
    assert key.exists()


def test_delete_never_falls_back_to_a_permanent_delete(home, monkeypatch):
    monkeypatch.setitem(sys.modules, "send2trash", None)  # makes "import send2trash" fail
    target = home / "Documents" / "old.txt"
    target.write_text("x", encoding="utf-8")
    result = fc.delete_file(str(target))
    assert "nothing was deleted" in result
    assert target.exists()


# ── move_file ──────────────────────────────────────────────────────────────────


def test_move_inside_home_works(home):
    src = home / "Desktop" / "a.txt"
    src.write_text("x", encoding="utf-8")
    fc.move_file(str(src), str(home / "Documents"))
    assert (home / "Documents" / "a.txt").exists()
    assert not src.exists()


def test_move_to_outside_home_is_blocked_and_source_stays(home, outside):
    src = home / "Desktop" / "a.txt"
    src.write_text("x", encoding="utf-8")
    assert blocked(fc.move_file(str(src), str(outside)))
    assert src.exists()
    assert not (outside / "a.txt").exists()


def test_move_into_protected_folder_is_blocked(home):
    src = home / "Desktop" / "a.txt"
    src.write_text("x", encoding="utf-8")
    assert blocked(fc.move_file(str(src), str(home / ".ssh")))
    assert src.exists()


def test_move_of_a_standard_folder_is_blocked(home):
    assert blocked(fc.move_file(str(home / "Desktop"), str(home / "Documents")))
    assert (home / "Desktop").is_dir()


def test_move_from_outside_home_is_blocked(home, outside):
    src = outside / "a.txt"
    src.write_text("x", encoding="utf-8")
    assert blocked(fc.move_file(str(src), str(home / "Desktop")))
    assert src.exists()


# ── copy_file ──────────────────────────────────────────────────────────────────


def test_copy_into_home_from_anywhere_works(home, outside):
    src = outside / "a.txt"
    src.write_text("x", encoding="utf-8")
    fc.copy_file(str(src), str(home / "Desktop"))
    assert (home / "Desktop" / "a.txt").read_text(encoding="utf-8") == "x"
    assert src.exists()


def test_copy_to_outside_home_is_blocked(home, outside):
    src = home / "Desktop" / "a.txt"
    src.write_text("x", encoding="utf-8")
    assert blocked(fc.copy_file(str(src), str(outside)))
    assert not (outside / "a.txt").exists()


# ── rename_file ────────────────────────────────────────────────────────────────


def test_rename_inside_home_works(home):
    src = home / "Desktop" / "a.txt"
    src.write_text("x", encoding="utf-8")
    assert fc.rename_file(str(src), "b.txt") == "Renamed: a.txt → b.txt"
    assert (home / "Desktop" / "b.txt").exists()


def test_rename_cannot_escape_home_through_the_new_name(home, outside):
    src = home / "Desktop" / "a.txt"
    src.write_text("x", encoding="utf-8")
    result = fc.rename_file(str(src), "../../outside/a.txt")
    assert blocked(result)
    assert src.exists()
    assert not (outside / "a.txt").exists()


def test_rename_of_a_standard_folder_is_blocked(home):
    assert blocked(fc.rename_file(str(home / "Documents"), "Stuff"))
    assert (home / "Documents").is_dir()


# ── symlinks ───────────────────────────────────────────────────────────────────


@pytest.mark.skipif(
    sys.platform == "win32", reason="creating symlinks needs elevated rights on Windows"
)
def test_write_through_a_symlink_that_leaves_home_is_blocked(home, outside):
    (home / "Desktop" / "link").symlink_to(outside, target_is_directory=True)
    assert blocked(fc.write_file(str(home / "Desktop" / "link" / "evil.txt"), "x"))
    assert not (outside / "evil.txt").exists()


# ── through the model-facing dispatcher ────────────────────────────────────────


def test_dispatcher_create_file_on_the_desktop_works(home):
    result = fc.file_controller(
        {"action": "create_file", "path": "desktop", "name": "todo.txt", "content": "milk"}
    )
    assert result == "File created: todo.txt"
    assert (home / "Desktop" / "todo.txt").read_text(encoding="utf-8") == "milk"


def test_dispatcher_delete_of_a_standard_folder_is_blocked(home, trash):
    result = fc.file_controller({"action": "delete", "path": "documents"})
    assert blocked(result)
    assert trash == []


def test_dispatcher_write_outside_home_is_blocked(home, outside):
    result = fc.file_controller(
        {"action": "write", "path": str(outside), "name": "x.txt", "content": "x"}
    )
    assert blocked(result)
    assert not (outside / "x.txt").exists()


# ── reading, opening and copying secrets ───────────────────────────────────────


def test_read_file_returns_an_ordinary_file(home):
    (home / "Documents" / "a.txt").write_text("hello", encoding="utf-8")
    assert fc.read_file(str(home / "Documents" / "a.txt")) == "hello"


def test_read_file_outside_home_is_still_allowed(home, outside):
    (outside / "a.txt").write_text("hello", encoding="utf-8")
    assert fc.read_file(str(outside / "a.txt")) == "hello"


def test_read_file_refuses_ssh_keys(home):
    (home / ".ssh" / "id_rsa").write_text("PRIVATE", encoding="utf-8")
    result = fc.read_file(str(home / ".ssh" / "id_rsa"))
    assert blocked(result)
    assert "PRIVATE" not in result


def test_read_file_refuses_the_assistants_own_api_key_file(home, outside):
    keys = outside / "friday" / "config" / "api_keys.json"
    keys.parent.mkdir(parents=True)
    keys.write_text('{"gemini_api_key": "AIza-secret"}', encoding="utf-8")
    result = fc.read_file(str(keys))
    assert blocked(result)
    assert "AIza" not in result


def test_read_file_allows_env_templates(home):
    (home / "Documents" / ".env.example").write_text("KEY=", encoding="utf-8")
    assert fc.read_file(str(home / "Documents" / ".env.example")) == "KEY="


def test_dispatcher_read_of_a_secret_is_refused(home):
    (home / "Desktop" / ".env").write_text("TOKEN=abc", encoding="utf-8")
    result = fc.file_controller({"action": "read", "path": "desktop", "name": ".env"})
    assert blocked(result)
    assert "abc" not in result


@pytest.fixture
def launched(monkeypatch):
    """Record what open_file tries to launch instead of starting a real application."""
    calls = []
    monkeypatch.setattr(fc.subprocess, "Popen", lambda *a, **k: calls.append(a))
    monkeypatch.setattr(fc.os, "startfile", lambda path: calls.append(path), raising=False)
    return calls


def test_open_file_launches_an_ordinary_file(home, launched):
    target = home / "Documents" / "a.txt"
    target.write_text("x", encoding="utf-8")
    assert fc.open_file(str(target)) == "Opened: a.txt"
    assert len(launched) == 1


def test_open_file_refuses_secrets_and_protected_folders(home, launched):
    (home / ".ssh" / "id_rsa").write_text("PRIVATE", encoding="utf-8")
    (home / "Desktop" / ".env").write_text("TOKEN=abc", encoding="utf-8")
    assert blocked(fc.open_file(str(home / ".ssh" / "id_rsa")))
    assert blocked(fc.open_file(str(home / ".ssh")))
    assert blocked(fc.open_file("desktop", name=".env"))
    assert launched == []


def test_copy_of_a_secret_file_is_refused(home):
    key = home / ".ssh" / "id_rsa"
    key.write_text("PRIVATE", encoding="utf-8")
    assert blocked(fc.copy_file(str(key), str(home / "Desktop")))
    assert not (home / "Desktop" / "id_rsa").exists()


def test_copying_a_folder_leaves_secret_files_behind(home):
    project = home / "Documents" / "proj"
    (project / "config").mkdir(parents=True)
    (project / "main.py").write_text("print(1)", encoding="utf-8")
    (project / "config" / "api_keys.json").write_text("{}", encoding="utf-8")
    (project / ".env").write_text("TOKEN=abc", encoding="utf-8")
    (project / ".env.example").write_text("TOKEN=", encoding="utf-8")

    fc.copy_file(str(project), str(home / "Desktop" / "proj_copy"))

    copied = home / "Desktop" / "proj_copy"
    assert (copied / "main.py").exists()
    assert (copied / ".env.example").exists()
    assert not (copied / "config" / "api_keys.json").exists()
    assert not (copied / ".env").exists()
