"""P13 review: the 12-training measurement records exit status, peak memory and OOM."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from infra.tools.labstress import measure, parse_bytes, summarize

MIB = 1024**2


@pytest.mark.parametrize(
    ("text", "expected"),
    [("12.5MiB", int(12.5 * MIB)), ("1GiB", 1024**3), ("512B", 512), ("300kB", 300 * 1024)],
)
def test_parse_bytes(text: str, expected: int) -> None:
    assert parse_bytes(text) == expected


def test_parse_bytes_rejects_garbage() -> None:
    with pytest.raises(ValueError):
        parse_bytes("lots")


class FakeDocker:
    """A scripted docker: per-container exit status, memory and cgroup counters."""

    def __init__(self, *, exit_codes: dict[str, int], peaks: dict[str, str], oom: set[str]) -> None:
        self.exit_codes = exit_codes
        self.peaks = peaks
        self.oom = oom
        self.calls: list[list[str]] = []

    async def __call__(self, argv: list[str]) -> tuple[int, str]:
        self.calls.append(argv)
        await asyncio.sleep(0)
        if argv[:2] == ["docker", "stats"]:
            return 0, "".join(f"{n}\t{u} / 384MiB\n" for n, u in self.peaks.items())
        if argv[:2] == ["docker", "inspect"]:
            name = argv[-1]
            return 0, f"{'true' if name in self.oom else 'false'} {384 * MIB}\n"
        if argv[:2] == ["docker", "exec"]:
            name = argv[2]
            if argv[3] == "cat" and argv[4].endswith("memory.peak"):
                return 0, f"{parse_bytes(self.peaks[name].replace(' ', ''))}\n"
            if argv[3] == "cat" and argv[4].endswith("memory.events"):
                return 0, f"low 0\nhigh 0\nmax 0\noom 0\noom_kill {1 if name in self.oom else 0}\n"
            return self.exit_codes.get(name, 0), "boom\n" if self.exit_codes.get(name) else ""
        raise AssertionError(argv)


def _run(fake: FakeDocker, names: list[str]) -> dict[str, object]:
    results = asyncio.run(
        measure(names, lambda n, i: f"train {n} {i}", run=fake, sample_every=0.01)
    )
    return summarize(results)


def test_a_clean_run_of_twelve_reports_peaks_and_passes() -> None:
    names = [f"asso-lab-l{i:02d}" for i in range(12)]
    fake = FakeDocker(
        exit_codes={}, peaks={n: f"{200 + i}MiB" for i, n in enumerate(names)}, oom=set()
    )
    report = _run(fake, names)
    assert report["runs"] == 12 and report["failed"] == 0
    assert report["max_peak_mib"] == 211.0
    assert all(c["exit_status"] == 0 and c["oom_kills"] == 0 for c in report["containers"])  # type: ignore[attr-defined]
    execs = [c for c in fake.calls if c[:2] == ["docker", "exec"] and c[3] == "sh"]
    assert len(execs) == 12, "one training command per container, all started together"


def test_a_failed_exit_status_is_reported_with_the_output_tail() -> None:
    names = ["asso-lab-a", "asso-lab-b"]
    fake = FakeDocker(exit_codes={"asso-lab-b": 137}, peaks={n: "100MiB" for n in names}, oom=set())
    report = _run(fake, names)
    assert report["failed"] == 1
    bad = report["containers"][1]  # type: ignore[index]
    assert bad["exit_status"] == 137 and bad["stderr_tail"] == "boom\n"
    assert any("status 137" in p for p in bad["problems"])


def test_an_oom_kill_fails_even_when_the_command_exit_looks_fine() -> None:
    names = ["asso-lab-a"]
    fake = FakeDocker(exit_codes={}, peaks={"asso-lab-a": "383MiB"}, oom={"asso-lab-a"})
    report = _run(fake, names)
    assert report["failed"] == 1
    problems = report["containers"][0]["problems"]  # type: ignore[index]
    assert any("OOM" in p for p in problems)


def test_a_peak_above_the_limit_fails() -> None:
    names = ["asso-lab-a"]
    fake = FakeDocker(exit_codes={}, peaks={"asso-lab-a": "500MiB"}, oom=set())
    report = _run(fake, names)
    assert report["failed"] == 1


def test_demo_packages_are_distinct_and_valid(tmp_path: Path) -> None:
    from asso.runtime.archive import load_package
    from infra.tools.demo_packages import write_demo_packages

    out = tmp_path / "pkgs"
    learners = [f"learner-{i:02d}" for i in range(12)]
    digests = write_demo_packages(out, learners)
    assert len(set(digests.values())) == 12
    for learner in learners:
        # full strict validation is Linux-only and timing-sensitive; the archive and ONNX
        # graph checks of load_package run everywhere (strict validation runs in CI infra)
        assert load_package(out / f"{learner}.asso") is not None
