"""Positiv + regressione + negativo: fixture P01 presenti e valide."""

import json
from typing import Any
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURES_PATH = REPO_ROOT / "docs" / "rules" / "fixtures" / "fixtures.json"

ALLOWED_CATEGORIES = {
    "multiple_captures",
    "equal_value_priority",
    "primiera",
    "last_move",
    "tie",
    "residue",
}
ALLOWED_STATUS = {"DRAFT"}
EXPECTED_IDS = ["FIX-001", "FIX-002", "FIX-003", "FIX-004", "FIX-005", "FIX-006"]


def _load() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(FIXTURES_PATH.read_text(encoding="utf-8"))
    return data


def _validate_fixture(fx: dict[str, Any], allowed_categories: set[str], allowed_status: set[str]) -> None:
    for key in ("id", "title", "category", "status", "expected", "rules_version", "owner"):
        assert key in fx, f"missing required key: {key}"
    assert fx["category"] in allowed_categories, f"unknown category {fx['category']}"
    assert fx["status"] in allowed_status, f"unexpected status {fx['status']}"
    assert isinstance(fx["expected"], dict) and fx["expected"], "expected must be non-empty dict"
    assert fx["rules_version"].startswith("scopone-"), "rules_version must match scopone prefix"


def test_fixtures_file_is_valid_json() -> None:
    data = _load()
    assert isinstance(data, dict)
    assert "fixtures" in data


def test_fixture_version_and_status() -> None:
    data = _load()
    assert data["fixture_version"] == "scopone-0.1.0-draft"
    assert data["status"] == "DRAFT"


def test_ids_are_unique_and_expected() -> None:
    data = _load()
    ids = [fx["id"] for fx in data["fixtures"]]
    assert len(ids) == len(set(ids))
    assert set(ids) == set(EXPECTED_IDS)


def test_every_fixture_is_structurally_valid() -> None:
    data = _load()
    for fx in data["fixtures"]:
        _validate_fixture(fx, ALLOWED_CATEGORIES, ALLOWED_STATUS)


def test_every_fixture_has_category_and_expected() -> None:
    data = _load()
    for fx in data["fixtures"]:
        assert fx["category"] in ALLOWED_CATEGORIES
        assert isinstance(fx["expected"], dict) and len(fx["expected"]) >= 1


def test_negative_fixture_missing_required_fields_is_rejected() -> None:
    data = _load()
    bad = dict(data["fixtures"][0])
    del bad["expected"]
    del bad["owner"]
    try:
        _validate_fixture(bad, ALLOWED_CATEGORIES, ALLOWED_STATUS)
    except AssertionError:
        pass
    else:  # pragma: no cover - should not reach here
        raise AssertionError("fixture missing required fields must raise")


def test_negative_fixture_with_unknown_category_is_rejected() -> None:
    data = _load()
    bad = dict(data["fixtures"][0])
    bad["category"] = "not-a-real-category"
    try:
        _validate_fixture(bad, ALLOWED_CATEGORIES, ALLOWED_STATUS)
    except AssertionError:
        pass
    else:  # pragma: no cover
        raise AssertionError("unknown category must raise")


def test_regression_fixture_ids_remain_pinned() -> None:
    data = _load()
    assert [fx["id"] for fx in data["fixtures"]] == EXPECTED_IDS
