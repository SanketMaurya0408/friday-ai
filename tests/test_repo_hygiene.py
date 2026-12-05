"""Guards against committing secrets or personal data (Build Week definition of done, item 6)."""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN_TRACKED = ("config/api_keys.json", "memory/long_term.json")

SECRET_PATTERNS = [
    re.compile(r"AIza[0-9A-Za-z_\-]{30,}"),  # Google API key
    re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}"),  # OpenAI-style secret key
    re.compile(r"\bghp_[A-Za-z0-9]{30,}"),  # GitHub personal access token
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{30,}"),
    re.compile(r"\bxox[bp]-[A-Za-z0-9\-]{10,}"),  # Slack token
]


@pytest.fixture(scope="module")
def tracked_files():
    try:
        result = subprocess.run(
            ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True
        )
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    return [line for line in result.stdout.splitlines() if line]


def test_secret_and_personal_files_are_not_tracked(tracked_files):
    leaked = [path for path in FORBIDDEN_TRACKED if path in tracked_files]
    assert not leaked, f"remove from git (git rm --cached): {leaked}"


def test_no_python_bytecode_is_tracked(tracked_files):
    junk = [p for p in tracked_files if "__pycache__/" in p or p.endswith(".pyc")]
    assert not junk, f"bytecode should be ignored, not committed: {junk[:5]}"


def test_no_key_shaped_strings_in_tracked_text_files(tracked_files):
    findings = []
    for relative in tracked_files:
        path = ROOT / relative
        if not path.is_file() or path.stat().st_size > 1_000_000:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue  # binary file
        for pattern in SECRET_PATTERNS:
            if pattern.search(text):
                findings.append(f"{relative} matches {pattern.pattern}")
    assert not findings, "possible secret committed:\n" + "\n".join(findings)
