"""P13 review B1 - onboarding wrapper: parsing, fail-closed token check, 0600 output."""

from __future__ import annotations

import json
import os
from collections.abc import Sequence
from pathlib import Path

import pytest

from infra.tools.onboard import OnboardError, main, onboard, parse_token

EDITION = "3a2818ea-7209-4cdc-a6ac-4b5a69bdb35b"
TOKEN = "asso_" + "A" * 43


class FakeStack:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.n = 0

    def __call__(self, argv: Sequence[str]) -> str:
        self.calls.append(list(argv))
        if "create-edition" in argv:
            return EDITION + "\n"
        self.n += 1
        return f"principal_id: p{self.n}\ntoken (shown once): asso_{self.n:0>43}\n"


def test_onboard_creates_edition_teacher_and_one_student_each() -> None:
    fake = FakeStack()
    result = onboard(
        compose=["docker", "compose"],
        roster=["ada", "alan"],
        edition_name="Pilot",
        admin_token=TOKEN,
        run=fake,
    )
    assert result["edition_id"] == EDITION and result["admin"] == TOKEN
    students = result["students"]
    assert isinstance(students, dict) and set(students) == {"ada", "alan"}
    assert len({result["coach"], *students.values()}) == 3, "tokens are distinct"
    roles = [c[c.index("--role") + 1] for c in fake.calls if "--role" in c]
    assert roles == ["coach", "student", "student"]
    assert all(c[c.index("--admin-token") + 1] == TOKEN for c in fake.calls if "--role" in c)
    assert all(
        c[:8] == ["docker", "compose", "run", "--rm", "--no-deps", "api", "python", "-m"]
        for c in fake.calls
    )


def test_a_token_without_the_prefix_is_refused_before_any_command() -> None:
    """Regression (review B1): the guide's old raw secret could never authenticate."""
    fake = FakeStack()
    with pytest.raises(OnboardError, match="asso_"):
        onboard(compose=["x"], roster=["ada"], edition_name="P", admin_token="deadbeef", run=fake)
    assert fake.calls == []


def test_unparseable_output_fails_closed() -> None:
    with pytest.raises(OnboardError):
        parse_token("AuthenticationRequired: malformed bearer credential")

    def bad(argv: Sequence[str]) -> str:
        return "an edition was not created"

    with pytest.raises(OnboardError, match="edition id"):
        onboard(compose=["x"], roster=["ada"], edition_name="P", admin_token=TOKEN, run=bad)


def test_cli_writes_a_private_file_and_never_overwrites(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("ARENA_ADMIN_BOOTSTRAP_TOKEN", TOKEN)
    roster = tmp_path / "roster.txt"
    roster.write_text(chr(10).join(["ada", "alan", ""]), encoding="utf-8")
    out = tmp_path / "tokens.json"
    args = ["--roster", str(roster), "--edition", "P", "--out", str(out)]
    assert main(args, run=FakeStack()) == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert set(data["students"]) == {"ada", "alan"}
    if os.name != "nt":
        assert out.stat().st_mode & 0o077 == 0
    second = FakeStack()
    assert main(args, run=second) == 1, "tokens are shown once: no file, no issuing"
    assert second.calls == [], "nothing was provisioned when the output already exists"
    assert "refusing" in capsys.readouterr().err


def test_cli_without_the_environment_token_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("ARENA_ADMIN_BOOTSTRAP_TOKEN", raising=False)
    roster = tmp_path / "roster.txt"
    roster.write_text("ada\n", encoding="utf-8")
    assert main(["--roster", str(roster), "--edition", "P", "--out", str(tmp_path / "t.json")]) == 1
    assert "asso_" in capsys.readouterr().err
