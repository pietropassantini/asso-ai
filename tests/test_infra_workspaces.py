"""P13 — persistent learner workspaces: generation, hardening, disk quota."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
import yaml

from infra.tools.workspaces import (
    directory_usage,
    main,
    quota_report,
    read_roster,
    render_override,
    validate_roster,
)


def test_override_has_one_hardened_service_per_learner() -> None:
    roster = ["ada-lovelace", "alan-turing", "grace-hopper"]
    document = yaml.safe_load(render_override(roster))
    assert sorted(document["services"]) == [f"lab-{name}" for name in roster]
    for name in roster:
        service = document["services"][f"lab-{name}"]
        assert service["network_mode"] == "none"
        assert service["read_only"] is True
        assert service["cap_drop"] == ["ALL"]
        assert "no-new-privileges:true" in service["security_opt"]
        assert service["user"] == "10001:10001"
        assert service["profiles"] == ["labs"]
        assert service["memswap_limit"] == service["mem_limit"]
        assert service["volumes"] == [f"${{WORKSPACES_DIR:-./workspaces}}/{name}:/workspace"]
        assert not service.get("privileged")


def test_each_learner_gets_a_distinct_workspace_directory() -> None:
    document = yaml.safe_load(render_override(["aaa", "bbb"]))
    mounts = [s["volumes"][0] for s in document["services"].values()]
    assert len(set(mounts)) == 2


@pytest.mark.parametrize(
    "bad",
    [
        "../etc",
        "A-upper",
        "a",
        "with space",
        "semi;colon",
        "-leading",
        "trailing-",
        "x" * 40,
        "a/b",
    ],
)
def test_hostile_or_malformed_ids_are_refused(bad: str) -> None:
    """Negative: ids become container names and paths, so they are strictly validated."""
    with pytest.raises(ValueError):
        validate_roster([bad])


def test_duplicates_empty_and_oversized_rosters_are_refused() -> None:
    with pytest.raises(ValueError, match="duplicate"):
        validate_roster(["abc", "abc"])
    with pytest.raises(ValueError, match="empty"):
        validate_roster([])
    with pytest.raises(ValueError, match="at most"):
        validate_roster([f"learner-{i:03d}" for i in range(25)])


def test_roster_file_ignores_comments_and_blank_lines() -> None:
    assert read_roster("# class 2027\nabc\n\n  def  # trailing\n") == ["abc", "def"]


def test_quota_flags_only_workspaces_over_the_limit(tmp_path: Path) -> None:
    (tmp_path / "small").mkdir()
    (tmp_path / "small" / "a.bin").write_bytes(b"x" * 100)
    (tmp_path / "big").mkdir()
    (tmp_path / "big" / "nested").mkdir()
    (tmp_path / "big" / "nested" / "b.bin").write_bytes(b"x" * 5000)
    report = quota_report(tmp_path, 1000)
    assert report["over_quota"] == ["big"]
    assert report["workspaces"]["small"]["over_quota"] is False  # type: ignore[index]
    assert directory_usage(tmp_path / "big") == 5000


def test_quota_does_not_follow_symlinks(tmp_path: Path) -> None:
    """Regression: a link to a huge or foreign tree must not be counted or traversed."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "huge.bin").write_bytes(b"x" * 10_000)
    workspace = tmp_path / "root" / "learner"
    workspace.mkdir(parents=True)
    try:
        os.symlink(outside, workspace / "link", target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable on this platform")
    assert directory_usage(workspace) == 0


def test_cli_generate_and_quota(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    roster = tmp_path / "roster.txt"
    roster.write_text("abc\ndef\n", encoding="utf-8")
    out = tmp_path / "compose.workspaces.yml"
    assert main(["generate", "--roster", str(roster), "--out", str(out)]) == 0
    assert (tmp_path / "workspaces" / "abc").is_dir()
    assert "lab-def" in out.read_text(encoding="utf-8")
    (tmp_path / "workspaces" / "abc" / "f").write_bytes(b"x" * 10)
    assert main(["quota", "--root", str(tmp_path / "workspaces"), "--limit", "1g"]) == 0
    assert main(["quota", "--root", str(tmp_path / "workspaces"), "--limit", "5"]) == 1
    capsys.readouterr()
