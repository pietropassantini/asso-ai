"""Negativo: scan dei secret nel repository tracked.

Questo file NON deve contenere i pattern di secret letterali: i pattern sono
costruiti per concatenazione a runtime, così il proprio file resta pulito.
"""

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
EXCLUDED_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__"}
SKIP_SUFFIXES = {".pyc", ".pyo", ".pyd", ".dll", ".exe", ".onnx"}

# Costruiti per concatenazione, non letterali, per non farsi flaggare qui.
_PATS = [
    re.compile("A" + "K" + "I" + "A"),  # AWS access key id
    re.compile("gh" + "p_" + r"[A-Za-z0-9]{20,}"),  # GitHub PAT
    re.compile("s" + "k-" + r"[A-Za-z0-9_-]{16,}"),  # generic API key
    re.compile("-----BEGIN " + "PRIVATE KEY-----"),  # PEM private key
    re.compile("BEGIN " + "ENCRYPTED PRIVATE"),  # encrypted PEM
    re.compile("xox" + "[ab]" + "-" + r"[0-9A-Za-z]{10,}"),  # Slack token
]


def _iter_files() -> list[Path]:
    files = []
    for path in REPO_ROOT.rglob("*"):
        if not path.is_file():
            continue
        if any(part in EXCLUDED_DIRS for part in path.parts):
            continue
        if path.suffix.lower() in SKIP_SUFFIXES:
            continue
        files.append(path)
    return files


def test_no_secret_patterns_found() -> None:
    findings = []
    for path in _iter_files():
        try:
            content = path.read_text(encoding="utf-8", errors="strict")
        except (UnicodeDecodeError, ValueError):
            continue
        for pattern in _PATS:
            if pattern.search(content):
                findings.append(str(path))
                break
    assert not findings, f"potential secrets in: {findings}"
