"""Safety checks for tools that touch the user's machine.

Pure Python with no OS or network calls, so every rule here is unit-testable on any
platform. ``tests/test_safety.py`` documents the behaviour it guarantees.

Four controls:

* ``resolve_in_workspace`` keeps file paths inside a chosen workspace folder.
* ``resolve_user_path`` builds on it for the file tools: changes stay inside the user's
  home folder, a few sensitive folders are off limits, and the home folder and its
  standard folders cannot be deleted, moved or renamed.
* ``resolve_for_read`` is the read-side rule: credential folders and files that look like
  secrets (API key files, ``.env``, private keys) cannot be read, opened or copied.
* ``classify_command`` sorts a shell command into read-only, needs-approval, or blocked.

``actions/file_controller.py`` and ``actions/code_helper.py`` use the path checks,
``actions/dev_agent.py`` keeps generated files inside the project folder with
``resolve_in_workspace``, and ``actions/cmd_control.py`` uses ``classify_command`` for
commands that did not come from its own templates.

Pattern matching cannot make an arbitrary shell command safe. Treat these checks as one
layer next to explicit user approval and a restricted workspace, never as a sandbox.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

MAX_COMMAND_LENGTH = 500

# Folders directly under the home folder that the file tools never change: credentials,
# and AppData, which holds the Windows Startup folder (a persistence route).
PROTECTED_HOME_FOLDERS = (".ssh", ".gnupg", ".aws", "AppData")
# Folders that may be used but not deleted, moved or renamed themselves.
STANDARD_HOME_FOLDERS = ("Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos")

# File names that hold secrets wherever they are (matched case-insensitively), and
# extensions of key and credential-store files. ``.env.example`` style templates are fine.
SENSITIVE_FILE_NAMES = frozenset({
    "api_keys.json", ".env", ".netrc", ".pypirc", ".git-credentials",
    "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519",
})
SENSITIVE_FILE_SUFFIXES = (".pem", ".key", ".ppk", ".p12", ".pfx", ".kdbx")
ENV_TEMPLATE_SUFFIXES = (".example", ".sample", ".template")

# Windows paths are case-insensitive, so compare folder names in lower case.
_PROTECTED = frozenset(name.lower() for name in PROTECTED_HOME_FOLDERS)
_STANDARD = frozenset(name.lower() for name in STANDARD_HOME_FOLDERS)


class WorkspaceEscapeError(ValueError):
    """A path resolved to a location outside the approved workspace."""


class ProtectedPathError(WorkspaceEscapeError):
    """A path is inside the workspace but the operation on it is not allowed."""


def resolve_in_workspace(path: str | Path, workspace: str | Path) -> Path:
    """Return ``path`` resolved to an absolute path inside ``workspace``.

    Relative paths are taken relative to the workspace. ``..`` segments and symlinks are
    resolved before the check, so neither can lead out of the workspace.

    Raises:
        WorkspaceEscapeError: if the resolved path is not inside the workspace.
    """
    if "\x00" in str(path):
        raise WorkspaceEscapeError("path contains a NUL byte")

    root = Path(workspace).expanduser().resolve()
    candidate = Path(path).expanduser()
    if not candidate.is_absolute():
        candidate = root / candidate

    resolved = candidate.resolve()
    if not resolved.is_relative_to(root):
        raise WorkspaceEscapeError(f"{str(path)!r} is outside the workspace {str(root)!r}")
    return resolved


def resolve_user_path(path: str | Path, home: str | Path, *, destructive: bool = False) -> Path:
    """Resolve a path the file tools are about to change.

    The path must end up inside ``home`` (relative paths are taken relative to it) and
    must not be inside one of ``PROTECTED_HOME_FOLDERS``. With ``destructive=True``
    (delete, move or rename of the path itself) it also must not be the home folder or
    one of ``STANDARD_HOME_FOLDERS``; the contents of those folders are fine.

    Raises:
        WorkspaceEscapeError: the path is outside ``home``.
        ProtectedPathError: the path is inside ``home`` but not allowed for this operation.
    """
    resolved = resolve_in_workspace(path, home)
    root = Path(home).expanduser().resolve()
    parts = resolved.relative_to(root).parts
    first = parts[0].lower() if parts else ""

    if first in _PROTECTED:
        raise ProtectedPathError(f"{parts[0]!r} is a protected folder")
    if destructive and (not parts or (len(parts) == 1 and first in _STANDARD)):
        what = "the home folder" if not parts else f"the {parts[0]!r} folder itself"
        raise ProtectedPathError(f"refusing to delete, move or rename {what}")
    return resolved


def is_sensitive_file(path: str | Path) -> bool:
    """True if the file name looks like it holds secrets (API keys, .env, private keys)."""
    name = Path(path).name.lower()
    if name in SENSITIVE_FILE_NAMES or name.endswith(SENSITIVE_FILE_SUFFIXES):
        return True
    return name.startswith(".env.") and not name.endswith(ENV_TEMPLATE_SUFFIXES)


def resolve_for_read(path: str | Path, home: str | Path) -> Path:
    """Resolve a path the file tools are about to read, open or copy from.

    Unlike ``resolve_user_path`` this allows paths anywhere (reading is harmless for most
    files), but refuses files that look like secrets and anything inside one of
    ``PROTECTED_HOME_FOLDERS``. Relative paths are taken relative to ``home``. Both the
    name that was asked for and the name it resolves to are checked, so a harmless-looking
    symlink to a key file is refused too.

    Raises:
        WorkspaceEscapeError: the path contains a NUL byte.
        ProtectedPathError: the path is a protected folder or a sensitive file.
    """
    if "\x00" in str(path):
        raise WorkspaceEscapeError("path contains a NUL byte")

    root = Path(home).expanduser().resolve()
    candidate = Path(path).expanduser()
    if not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve()

    if is_sensitive_file(candidate) or is_sensitive_file(resolved):
        raise ProtectedPathError(f"{resolved.name!r} looks like a credentials file")
    if resolved.is_relative_to(root):
        parts = resolved.relative_to(root).parts
        if parts and parts[0].lower() in _PROTECTED:
            raise ProtectedPathError(f"{parts[0]!r} is a protected folder")
    return resolved


def sensitive_names(directory: str | Path, names: list[str], home: str | Path) -> set[str]:
    """Names in ``directory`` that a recursive copy must skip (use as ``copytree(ignore=...)``).

    Skips secret-looking files anywhere, and the protected folders when ``directory`` is
    the home folder itself.
    """
    at_home = Path(directory).resolve() == Path(home).expanduser().resolve()
    return {
        name for name in names
        if is_sensitive_file(name) or (at_home and name.lower() in _PROTECTED)
    }


class Risk(StrEnum):
    READ_ONLY = "read_only"
    MODIFYING = "modifying"
    BLOCKED = "blocked"


@dataclass(frozen=True)
class Verdict:
    risk: Risk
    reason: str

    @property
    def allowed(self) -> bool:
        """False only for blocked commands."""
        return self.risk is not Risk.BLOCKED

    @property
    def needs_approval(self) -> bool:
        """True when the user must confirm before the command runs."""
        return self.risk is Risk.MODIFYING


# Chaining, redirection, substitution and cmd's ^ escape let one command smuggle in another.
_OPERATORS = re.compile(r"[&|;<>`^\r\n]|\$\(")

# Obfuscated or remote code execution.
_REMOTE_CODE = re.compile(
    r"invoke-expression|\biex\b|-enc(odedcommand)?\b|downloadstring|frombase64string",
    re.IGNORECASE,
)

# Destructive when they appear anywhere as a word: ``powershell Remove-Item ...`` and
# ``cmd /c rd /s /q ...`` are caught as well as the bare commands.
_DESTRUCTIVE_ANYWHERE = frozenset(
    {
        "del", "erase", "rd", "rmdir", "rm", "format", "diskpart", "fdisk", "mkfs",
        "reg", "bcdedit", "shutdown", "taskkill", "kill", "pkill", "stop-process",
        "remove-item", "ri", "restart-computer", "stop-computer", "clear-disk",
        "format-volume",
    }
)

# Destructive only as the program being run (``net user ... /add``, ``dd of=/dev/sda``).
_DESTRUCTIVE_FIRST = frozenset({"net", "dd", "sc", "cipher", "takeown", "icacls"})

# Programs that only read system state.
_READ_ONLY = frozenset(
    {"dir", "tasklist", "ipconfig", "ping", "netstat", "systeminfo", "ver", "hostname",
     "whoami", "tree", "where"}
)

# ``date`` and ``time`` print the value only with /t; without it they set it.
_READ_ONLY_WITH_T_FLAG = frozenset({"date", "time"})

_WORD = re.compile(r"[a-z0-9_.\-]+")
_T_FLAG = re.compile(r"(^|\s)/t(\s|$)")
_EXECUTABLE_SUFFIXES = (".exe", ".cmd", ".bat", ".com")


def _program_name(command: str) -> tuple[str, bool]:
    """Return the lower-cased program name and whether it was given as a path."""
    match = re.match(r"\s*[\"']?([^\s\"']+)", command)
    raw = match.group(1) if match else ""
    has_path = "/" in raw or "\\" in raw
    name = re.split(r"[\\/]", raw)[-1].lower()
    for suffix in _EXECUTABLE_SUFFIXES:
        if name.endswith(suffix):
            name = name[: -len(suffix)]
    return name, has_path


def classify_command(command: str) -> Verdict:
    """Classify a shell command. Unknown commands fail closed to ``MODIFYING``."""
    text = (command or "").strip()
    if not text:
        return Verdict(Risk.BLOCKED, "empty command")
    if len(text) > MAX_COMMAND_LENGTH:
        return Verdict(Risk.BLOCKED, f"command longer than {MAX_COMMAND_LENGTH} characters")
    if _OPERATORS.search(text):
        return Verdict(Risk.BLOCKED, "chaining, redirection and substitution are not allowed")
    if _REMOTE_CODE.search(text):
        return Verdict(Risk.BLOCKED, "obfuscated or remote code execution")

    lowered = text.lower()
    words = _WORD.findall(lowered)
    destructive = next((w for w in words if w in _DESTRUCTIVE_ANYWHERE), None)
    if destructive:
        return Verdict(Risk.BLOCKED, f"destructive command: {destructive}")

    program, has_path = _program_name(text)
    if program in _DESTRUCTIVE_FIRST:
        return Verdict(Risk.BLOCKED, f"destructive command: {program}")

    # A program given by path could be anything named like a safe tool, so never trust it.
    if not has_path:
        if program in _READ_ONLY:
            return Verdict(Risk.READ_ONLY, f"read-only command: {program}")
        if program in _READ_ONLY_WITH_T_FLAG and _T_FLAG.search(lowered):
            return Verdict(Risk.READ_ONLY, f"read-only command: {program} /t")

    return Verdict(Risk.MODIFYING, "not on the read-only list; needs approval")
