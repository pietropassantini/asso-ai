"""Positiv + regressione: il monorepo ha la struttura P00 attesa."""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

REQUIRED_FILES = [
    "AGENTS.md",
    "BACKLOG.md",
    "LICENSE",
    "README.md",
    ".gitignore",
    "pyproject.toml",
    "docs/PRD.md",
    "docs/ADR/ADR-TEMPLATE.md",
    "docs/steps/TEMPLATE.md",
    "docs/review/TEMPLATE.md",
    ".github/workflows/ci.yml",
    "reports/.gitkeep",
]

REQUIRED_DIRS = [
    "src/asso",
    "src/asso/engine",
    "src/asso/protocol",
    "src/asso/sdk",
    "src/asso/runtime",
    "src/asso/lab",
    "src/asso/bench",
    "src/asso/arena",
    "tests",
    "docs",
    "web",
    "academy",
    "experiments",
    "infra",
    "reports",
]

EXPECTED_SUBPACKAGES = [
    "engine",
    "protocol",
    "sdk",
    "runtime",
    "lab",
    "bench",
    "arena",
]


def _path(rel: str) -> Path:
    return REPO_ROOT / rel


def test_required_files_exist() -> None:
    for rel in REQUIRED_FILES:
        assert _path(rel).is_file(), f"missing required file: {rel}"


def test_required_directories_exist() -> None:
    for rel in REQUIRED_DIRS:
        assert _path(rel).is_dir(), f"missing required directory: {rel}"


def test_every_subpackage_is_initialized() -> None:
    for name in EXPECTED_SUBPACKAGES:
        assert _path(f"src/asso/{name}/__init__.py").is_file(), (
            f"src/asso/{name} is not a package: missing __init__.py"
        )


def test_no_unexpected_packages_in_src_asso() -> None:
    """Negative: only the documented subpackages exist under src/asso."""
    unexpected = {
        entry.name
        for entry in (REPO_ROOT / "src/asso").iterdir()
        if entry.is_dir() and entry.name != "__pycache__"
    } - set(EXPECTED_SUBPACKAGES)
    assert unexpected == set(), f"unexpected packages in src/asso: {sorted(unexpected)}"


def test_no_code_files_at_asso_root() -> None:
    """Negative: src/asso root holds only the package marker and no code."""
    unexpected = {
        entry.name for entry in (REPO_ROOT / "src/asso").iterdir() if entry.suffix == ".py"
    } - {"__init__.py"}
    assert unexpected == set(), f"unexpected code files at src root: {sorted(unexpected)}"


def test_ci_workflow_is_valid_yaml() -> None:
    """Regression: an unquoted `name: ...: ...` broke every CI job once."""
    import yaml

    document = yaml.safe_load((REPO_ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    assert document.get("jobs"), "the workflow must define jobs"
    for name, job in document["jobs"].items():
        assert job.get("steps"), f"job {name} has no steps"


def test_every_ci_step_has_a_mapping() -> None:
    """Regression: a malformed step must not silently disable a job."""
    import yaml

    document = yaml.safe_load((REPO_ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    for name, job in document["jobs"].items():
        for step in job["steps"]:
            assert isinstance(step, dict), f"job {name}: step {step!r} is not a mapping"
            assert "uses" in step or "run" in step, f"job {name}: step {step!r} does nothing"
