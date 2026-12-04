# SPDX-License-Identifier: MIT
"""P14 release, learner checkpoints and classroom cup regressions."""

import json
import posixpath
import sys
import unittest
from html.parser import HTMLParser
from pathlib import Path
from types import ModuleType
from typing import Literal
from zipfile import ZipFile

import numpy as np
import pytest

from academy import notebook, practice, rookie
from academy.day01 import checkpoint as day01
from academy.day01 import starter as starter01
from academy.day02 import checkpoint as day02
from academy.day02 import starter as starter02
from academy.day03 import checkpoint as day03
from academy.day03 import starter as starter03
from academy.day04 import checkpoint as day04
from academy.day04 import starter as starter04
from academy.day05 import checkpoint as day05
from academy.day05 import starter as starter05
from academy.teacher import cups, distribute, solutions
from asso.bench.report import verify_report
from asso.lab.__main__ import main as lab
from asso.runtime.archive import load_package
from asso.runtime.errors import ArchiveError
from asso.runtime.graph import load_model
from asso.runtime.numpy_backend import NumpyBackend
from asso.sdk.encoder import FEATURE_DIM, FEATURE_NAMES


class _HtmlReferences(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.references: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.references.extend(value for key, value in attrs if key in {"href", "src"} and value)


ACADEMY = Path(__file__).resolve().parents[1] / "academy"


@pytest.fixture
def complete_starters(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(starter01.RandomPolicy, "act", solutions.random_act)
    monkeypatch.setattr(starter02, "choose", solutions.choose)
    monkeypatch.setattr(starter03, "forward", solutions.forward)
    monkeypatch.setattr(starter04, "loss_and_gradients", solutions.loss_and_gradients)
    monkeypatch.setattr(starter05, "audit_split", solutions.audit_split)


@pytest.mark.parametrize("module", [day01, day02, day03, day04, day05])
def test_learner_checkpoints_with_recovery_reference(
    complete_starters: None, module: ModuleType
) -> None:
    suite = unittest.defaultTestLoader.loadTestsFromModule(module)
    result = unittest.TestResult()
    suite.run(result)
    assert result.testsRun >= 2
    assert result.wasSuccessful(), result.failures + result.errors


@pytest.mark.parametrize("day", distribute.DAYS)
def test_notebook_runs_offline(day: str) -> None:
    notebook.run(ACADEMY / f"day{day}" / "guided.ipynb")


def test_learner_release_excludes_teacher_artifacts_and_preserves_a_complete_kit(
    tmp_path: Path,
) -> None:
    path = tmp_path / "kit.zip"
    distribute.make_zip(path)
    with ZipFile(path) as archive:
        members = archive.namelist()
        assert len(set(members)) == len(members) == 63
        assert archive.testzip() is None
        assert all("/teacher/" not in name and "solution" not in name for name in members)
        theory = archive.read("academy/teoria.md").decode()
        assert "(teoria/index.html)" in theory
        for filename in ("index.html", *(f"giorno-{n}.html" for n in range(1, 6))):
            parser = _HtmlReferences()
            parser.feed(archive.read(f"academy/teoria/{filename}").decode())
            assert {"stile.css", "lezioni.js"} <= set(parser.references)
            for reference in parser.references:
                target = reference.partition("#")[0]
                if target:
                    assert posixpath.normpath(posixpath.join("academy/teoria", target)) in members
        assert "(teoria.md)" in archive.read("academy/README.md").decode()
        for day in distribute.DAYS:
            assert f"(day{day}/dispensa.md)" in theory
            handout = archive.read(f"academy/day{day}/dispensa.md").decode()
            assert (
                sum(
                    int(line.split()[1])
                    for line in handout.splitlines()
                    if line.startswith("## ") and " min · " in line
                )
                == 90
            )
            lesson = archive.read(f"academy/day{day}/lesson.md").decode()
            assert "(dispensa.md)" in lesson
            assert f"(../teoria/giorno-{int(day)}.html)" in lesson
            assert [
                int(line.split("|")[1])
                for line in lesson.splitlines()
                if line.startswith("| ") and line.split("|")[1].strip().isdigit()
            ] == [
                90,
                90,
                60,
                120,
                60,
                60,
            ]
            assert b"raise NotImplementedError" in archive.read(f"academy/day{day}/starter.py")
    copy = tmp_path / "second-kit.zip"
    distribute.make_zip(copy)
    assert path.read_bytes() == copy.read_bytes()
    with pytest.raises(FileExistsError):
        distribute.make_zip(path)


def test_practice_reproduces_legal_hands_and_pairs(complete_starters: None) -> None:
    first = practice.soak(hands=3, seed=23)
    assert first["moves"] == 120
    assert first == practice.soak(hands=3, seed=23)
    report = practice.paired(ACADEMY / "day02/weights.json", hands=2, seed=100)
    assert report["summary"]["hands_played"] == 4
    for first_play, second_play in zip(report["hands"][::2], report["hands"][1::2], strict=True):
        assert first_play["deal_digest"] == second_play["deal_digest"]
        assert first_play["orientation"] != second_play["orientation"]


@pytest.mark.parametrize(
    "raw",
    [
        '{"action_is_scopa":1,"action_is_scopa":2}',
        '{"hand:AD":1}',
        '{"action_is_scopa":true}',
        '{"action_is_scopa":101}',
        '{"action_is_scopa":NaN}',
        "{}",
        "[]",
        " " * 8193,
    ],
)
def test_rookie_refuses_malformed_or_unsupported_weights(tmp_path: Path, raw: str) -> None:
    path = tmp_path / "entry.json"
    path.write_text(raw, encoding="utf-8")
    with pytest.raises(ValueError):
        rookie.build_rookie(path, "demo")


def test_rookie_graph_preserves_score_order_and_canonical_ties(tmp_path: Path) -> None:
    path = tmp_path / "entry.json"
    path.write_text('{"action_is_capture":3,"action_is_scopa":-1}', encoding="utf-8")
    data = rookie.build_rookie(path, "demo")
    package = load_package(data)
    scorer = NumpyBackend(load_model(package.model_bytes))
    rows = np.zeros((4, FEATURE_DIM), dtype=np.float32)
    rows[:3, FEATURE_NAMES.index("action_is_capture")] = 1
    rows[2, FEATURE_NAMES.index("action_is_scopa")] = 1
    np.testing.assert_array_equal(scorer.score(rows), [3, 3, 2, 0])
    assert np.argmax(scorer.score(rows)) == 0
    assert data == rookie.build_rookie(path, "demo")


def test_cup_refuses_duplicate_models_under_different_names(tmp_path: Path) -> None:
    identical = ACADEMY / "day02/weights.json"
    with pytest.raises(ValueError, match="different models"):
        cups.run("rookie", [("a", identical), ("b", identical)], start=0, distributions=1)
    broken = tmp_path / "broken.asso"
    broken.write_bytes(b"invalid archive")
    with pytest.raises(ArchiveError):
        cups.run("neural", [("a", broken), ("b", broken)], start=0, distributions=1)


@pytest.mark.skipif(sys.platform != "linux", reason="strict isolation requires Linux")
@pytest.mark.parametrize("cup", ["rookie", "neural"])
def test_classroom_cups_replay_every_hand(cup: Literal["rookie", "neural"], tmp_path: Path) -> None:
    entries = []
    dataset = tmp_path / "training.assodset"
    if cup == "neural":
        assert lab(["generate", "--hands", "4", "--seed", "45000", "--out", str(dataset)]) == 0
    for index in (1, 2):
        label = f"entry-{index}"
        if cup == "rookie":
            path = tmp_path / f"{label}.json"
            path.write_text(json.dumps({"action_is_capture": index}), encoding="utf-8")
        else:
            path = tmp_path / f"{label}.asso"
            args = [
                "train",
                "--backend",
                "torch",
                "--data",
                str(dataset),
                "--seed",
                str(index),
                "--epochs",
                "1",
                "--hidden",
                "4",
                "--out-model",
                str(path),
            ]
            assert lab(args) == 0
        entries.append((label, path))
    report = cups.run(cup, entries, distributions=1, start=3)
    checked = verify_report(report)
    assert report["namespace"] == "development"
    assert checked["plays_replayed"] == 8
    assert not checked["certified"]
    assert not report["operational"]["forfeit_audit"]
    assert all(entrant["execution"]["certified"] for entrant in report["entrants"])
