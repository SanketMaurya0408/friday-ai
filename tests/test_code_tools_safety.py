"""code_helper and dev_agent write files on their own, from paths the model influences.

They must obey the same rules as file_controller: code_helper stays inside the home
folder and cannot read secrets, and dev_agent keeps every generated file inside its
project folder. Gemini is replaced by a fake model, so there is no network or API key.
"""

from pathlib import Path
from types import SimpleNamespace

import pytest

from actions import code_helper, dev_agent
from core.safety import WorkspaceEscapeError


@pytest.fixture
def home(tmp_path, monkeypatch):
    root = tmp_path / "home"
    for name in ("Desktop", ".ssh"):
        (root / name).mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: root))
    return root


@pytest.fixture
def outside(tmp_path):
    folder = tmp_path / "outside"
    folder.mkdir()
    return folder


class FakeModel:
    def __init__(self, text="print('hi')"):
        self.text = text

    def generate_content(self, *args, **kwargs):
        return SimpleNamespace(text=self.text)


# ── code_helper: saving ────────────────────────────────────────────────────────


def test_save_inside_home_works(home):
    status = code_helper._save_file(home / "Desktop" / "a.py", "x = 1")
    assert status.startswith("Saved to:")
    assert (home / "Desktop" / "a.py").read_text(encoding="utf-8") == "x = 1"


@pytest.mark.parametrize("where", ["outside", ".ssh/authorized_keys"])
def test_save_outside_home_or_into_protected_folders_is_blocked(home, outside, where):
    target = outside / "evil.py" if where == "outside" else home / where
    status = code_helper._save_file(target, "bad")
    assert status.startswith("Blocked for safety")
    assert not target.exists()


def test_write_does_not_claim_success_when_the_save_is_blocked(home, outside, monkeypatch):
    monkeypatch.setattr(code_helper, "_get_gemini", lambda: FakeModel("print(1)"))
    with pytest.raises(OSError, match="Blocked for safety"):
        code_helper._write("a script", "python", str(outside / "evil.py"))
    assert not (outside / "evil.py").exists()


def test_write_action_reports_the_refusal_to_the_user(home, outside, monkeypatch):
    monkeypatch.setattr(code_helper, "_get_gemini", lambda: FakeModel("print(1)"))
    result = code_helper._write_action("a script", "python", str(outside / "evil.py"), None)
    assert "Blocked for safety" in result
    assert "Code written" not in result


def test_write_action_saves_to_the_desktop_by_default(home, monkeypatch):
    monkeypatch.setattr(code_helper, "DESKTOP", home / "Desktop")
    monkeypatch.setattr(code_helper, "_get_gemini", lambda: FakeModel("print(1)"))
    result = code_helper._write_action("a script", "python", "", None)
    assert result.startswith("Code written.")
    assert (home / "Desktop" / "jarvis_code.py").read_text(encoding="utf-8") == "print(1)"


# ── code_helper: reading ───────────────────────────────────────────────────────


def test_read_file_returns_ordinary_code(home):
    (home / "Desktop" / "a.py").write_text("x = 1", encoding="utf-8")
    assert code_helper._read_file(str(home / "Desktop" / "a.py")) == ("x = 1", "")


def test_read_file_refuses_secrets(home):
    (home / ".ssh" / "id_rsa").write_text("PRIVATE", encoding="utf-8")
    (home / "Desktop" / ".env").write_text("TOKEN=abc", encoding="utf-8")
    for path in (home / ".ssh" / "id_rsa", home / "Desktop" / ".env"):
        content, error = code_helper._read_file(str(path))
        assert content == ""
        assert error.startswith("Blocked for safety")


# ── dev_agent ──────────────────────────────────────────────────────────────────


@pytest.fixture
def project(tmp_path, monkeypatch):
    folder = tmp_path / "JarvisProjects" / "demo"
    folder.mkdir(parents=True)
    monkeypatch.setattr(dev_agent, "_get_model", lambda name: FakeModel("print('hi')"))
    return folder


def _write(project_dir, path):
    return dev_agent._write_file(
        file_info={"path": path, "description": "entry point"},
        project_description="demo",
        all_files=[{"path": path}],
        language="python",
        project_dir=project_dir,
        already_written={},
    )


def test_generated_file_is_written_inside_the_project(project):
    assert _write(project, "src/app.py") == "print('hi')"
    assert (project / "src" / "app.py").read_text(encoding="utf-8") == "print('hi')"


@pytest.mark.parametrize("bad", ["../evil.py", "../../evil.py", "src/../../evil.py"])
def test_plan_paths_that_climb_out_of_the_project_are_refused(project, bad):
    with pytest.raises(WorkspaceEscapeError):
        _write(project, bad)
    assert not list(project.parent.glob("evil.py"))
    assert not list(project.parent.parent.glob("evil.py"))


def test_absolute_plan_paths_outside_the_project_are_refused(project, outside):
    with pytest.raises(WorkspaceEscapeError):
        _write(project, str(outside / "evil.py"))
    assert not (outside / "evil.py").exists()


def _fix(project_dir, entry_point):
    return dev_agent._fix_files(
        error_output="boom",
        project_description="demo",
        all_files=[{"path": entry_point}],
        file_codes={},
        language="python",
        project_dir=project_dir,
        entry_point=entry_point,
    )


def test_fixing_the_entry_point_rewrites_it_inside_the_project(project):
    assert _fix(project, "main.py") == {"main.py": "print('hi')"}
    assert (project / "main.py").read_text(encoding="utf-8") == "print('hi')"


def test_fix_never_writes_outside_the_project(project):
    assert _fix(project, "../evil.py") == {}  # refused, reported and skipped
    assert not list(project.parent.glob("evil.py"))
