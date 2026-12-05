"""The deprecated google.generativeai package is not in requirements.txt (issue #5)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", "tests", "node_modules"}
PATTERN = re.compile(r"^\s*(?:import|from)\s+google\.generativeai\b", re.MULTILINE)


def test_no_module_imports_the_deprecated_sdk():
    offenders = []
    for path in ROOT.rglob("*.py"):
        if SKIP_DIRS & set(path.relative_to(ROOT).parts):
            continue
        if PATTERN.search(path.read_text(encoding="utf-8", errors="ignore")):
            offenders.append(str(path.relative_to(ROOT)))
    assert not offenders, f"use core.gemini (google.genai) instead: {sorted(offenders)}"


def test_requirements_install_the_current_sdk():
    requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
    assert "google-genai" in requirements
    assert "google-generativeai" not in requirements
