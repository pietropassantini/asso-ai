<div align="center">

# 🃏 ASSO AI Championship

**Teach AI engineering through the Italian classic — by building agents that race in Scopone.**

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python: ≥ 3.12](https://img.shields.io/badge/python-%E2%89%A53.12-blue.svg)](pyproject.toml)
[![Code style: ruff](https://img.shields.io/badge/code%20style-ruff-261230.svg)](https://docs.astral.sh/ruff/)
[![Type check: mypy strict](https://img.shields.io/badge/mypy-strict-blue.svg)](https://mypy-lang.org/)
<!-- CI badge: uncomment once the public repo URL is fixed
[![CI](https://img.shields.io/badge/CI-green-brightgreen.svg)](https://github.com/<owner>/<repo>/actions)
-->

An 80-hour professional course where programmers with **zero ML background**
build an original decision model for [Scopone Scientifico](https://en.wikipedia.org/wiki/Scopone),
train it, export it as a sandboxed `.asso` package, and race it in
certified tournaments.

*We promise method, understanding and reproducibility — never that a model
will outplay a human expert.*

[Quickstart](#-quickstart) · [The journey](#-the-journey-academy) ·
[Architecture](#-architecture) · [Principles](#-design-principles) ·
[Roadmap](#-roadmap)

</div>

---

## Why Scopone?

Most AI courses live on toy problems: MNIST, gridworlds, perfect information.
Scopone Scientifico is different — a 40-card, four-player, partnership game
with **hidden information**, truces, scoring subtleties and no trivial
solution. It is:

- 🧩 **Rich enough to be honest**: imitation, reinforcement learning and
  self-play all have real something to chew on.
- 🇮🇹 **Culturally rooted**: a game every Italian knows, from *nonni* to
  tournament players — a perfect teaching vehicle.
- 🔬 **Scientifically well-defined**: a frozen, versioned rulebook
  (`scopone-0.1.0`) and expert-approved fixtures make every experiment
  auditable.

## What you get

| | |
|---|---|
| 🎓 **Academy** | 10 days × 8 hours of guided material: from a random agent to DQN, imitation learning and self-play (days 1–5 shipped, see [`academy/`](academy/README.md)) |
| ⚙️ **Engine** | Pure-Python, deterministic, headless authority on rules, legal moves and replay |
| 🔌 **Protocol & SDK** | Versioned per-seat observations, canonical encoder, agent interface and conformance tests |
| 📦 **`.asso` format** | Signed, checksummed model packages (ONNX) that run in an **isolated sandbox worker** — no arbitrary Python in tournaments |
| 🧪 **Lab** | Datasets, supervised training (NumPy/PyTorch), DQN reinforcement learning, self-play pools and public memory |
| 🏆 **Bench** | A **frozen statistical protocol** with public dev seeds, private holdout keys, a hash-chained ledger and replayable certified reports |
| 🏟️ **Arena** | FastAPI + Angular web UI with replays, leaderboards and editions |
| 🤖 **Agent governance** | The whole repo is built by AI agents under independent review and human sign-off — a live case study of the workflow we teach |

## ✨ Quickstart

Requires **Python ≥ 3.12**.

```bash
git clone <this repo> && cd asso
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"
.venv/Scripts/python -m pytest          # the whole suite
```

Play against the house baselines right away:

```bash
asso play --seat 1 --opponents classic          # one hand, you're the client
asso match --team-a model.asso --team-b classic --seed 1
```

Build your first trained model in three commands (CPU-only, optional PyTorch
via the `lab` extra):

```bash
python -m asso.lab generate --out data.assodset --hands 200 --teacher classic
python -m asso.lab train  --data data.assodset --backend numpy --out-model model.asso
python -m asso.lab compare --model model.asso --against classic --seeds 32
```

Race it in the certified bench, inspect and validate packages, serve inference
over REST — the full CLI tour is in [CLI reference](#-cli-reference).

## 🎓 The Journey (Academy)

Ten days, eight hours each, for programmers who have never touched ML:

| Day | Theme | You ship |
|---|---|---|
| [1](academy/day01/lesson.md) | Random agent | 1,000 verified legal hands + replay |
| [2](academy/day02/lesson.md) | Heuristics | Deterministic scorer, paired comparison, Rookie Cup |
| [3](academy/day03/lesson.md) | Neural network | Vectorized forward pass, numeric verification |
| [4](academy/day04/lesson.md) | Learning | Backprop, finite differences, train/validation curves |
| [5](academy/day05/lesson.md) | Imitation | PyTorch model, `.asso` export, Neural Cup |
| 6–10 | RL, self-play, tournaments, certification | *in progress (P15)* |

Start with [Come si costruisce un agente ASSO](academy/teoria.md); instructors
find everything in the [teacher guide](academy/teacher/README.md).
Course material is in Italian, code and docs in English.

## 🏗️ Architecture

```
src/asso/
  engine/     deterministic game authority (rules, legal moves, replay)
  protocol/   per-seat observations, canonical encoder (asso-canonical@0.1.0)
  sdk/        agent interface, export, conformance tests
  runtime/    sandboxed scoring worker — NumPy didactic + ONNX Runtime CPU
  lab/        datasets, supervised training, RL, self-play
  bench/      frozen statistical protocol + certified reporting
  arena/      FastAPI backend for the web Arena
web/          Arena UI (Angular)
academy/      10-day course material
tests/        pytest suite (positive, negative, regression)
docs/         PRD, ADRs, per-step specs and reviews
experiments/  research artefacts (not shipped)
infra/        Docker, CI, lab rollout
reports/      per-step evidence reports (committed)
```

Every model runs in a **strictly isolated worker** (no network, minimal
filesystem, CPU/RAM/time budgets — Linux-certified per ADR-0007). Sessions,
benchmarks and tournaments all consume the same frozen contracts.

## 🧭 Design principles

1. **Honesty over hype.** Benchmarks report descriptive numbers, never
   strength claims. Official claims require the frozen P10 protocol with
   private holdout seeds and a replay-verifiable ledger.
2. **Everything is reproducible.** Seeded RNGs, pinned dependencies,
   content digests on datasets and models, deterministic replay everywhere.
3. **Sandbox by default.** Tournament models are data, not code: checksummed
   ONNX packages scored inside an isolated worker. No pickles, no arbitrary
   Python, no path traversal, no zip bombs.
4. **Contracts before code.** Rules, protocol, encoder, bench and file formats
   are versioned, digested and frozen in ADRs before implementation.
5. **Evidence or it didn't happen.** Every step ships tests and a report with
   commands, outcomes, hashes and limits in [`reports/`](reports/).

## 🤖 Built by agents, verified by agents, approved by humans

This repository doubles as a **living demonstration** of the AI-assisted
workflow the course teaches: one agent implements a step, an independent agent
reviews it, humans sign off on scope, contracts and thresholds. Statuses move
through `TODO → IN_PROGRESS → WAITING_INDEPENDENT_REVIEW → APPROVED → DONE`
with no self-approval and no merge on FAIL. Read the
[governance contract](AGENTS.md) and the [ADR log](docs/ADR/) — every
interesting decision is recorded there.

## 📖 CLI reference

```bash
asso inspect model.asso                 # declared facts only, no inference
asso validate model.asso --json         # parity + isolated smoke hand
asso play --seat 1 --opponents classic  # one hand, stdin for the client seat
asso match --team-a model.asso --team-b classic --seed 1
asso bench model.asso --observations 64 # latency only, no strength claim
asso serve --token "$ASSO_API_TOKEN" --port 8765   # REST API (local/didactic)
```

Deep dives live in the contracts and evidence reports:
[CLI & REST](docs/ADR/0008-cli-and-rest-server.md) ·
[Lab & training](docs/ADR/0009-lab-datasets-and-training.md) ·
[RL](docs/ADR/0010-lab-reinforcement-learning.md) ·
[Self-play](docs/ADR/0011-selfplay-pools-memory.md) ·
[Official bench](docs/ADR/0012-official-bench-protocol.md)

## 🗺️ Roadmap

P00–P13 complete: engine, protocol, SDK, baselines, runtime, CLI, lab, bench,
Arena and infrastructure — all independently reviewed. Up next: Academy days
6–10 (P15), integrated validation (P16), didactic pilot (P17) and the
**Course Ready** release (P18). Track everything in
[`BACKLOG.md`](BACKLOG.md) and the [PRD](docs/PRD.md).

## 🧑‍💻 Contributing & development

- Dev dependencies are **pinned exactly** in `pyproject.toml`; no unpinned
  packages, ever.
- Lint (`ruff`), strict typing (`mypy`) and tests (`pytest`) must be green:

  ```bash
  .venv/Scripts/python -m ruff check .
  .venv/Scripts/python -m ruff format --check .
  .venv/Scripts/python -m mypy
  ```

- Every change follows the governance contract in [`AGENTS.md`](AGENTS.md):
  positive + negative + regression tests, evidence report, independent review.
- Lab (Docker) setup: [`docs/install-cpu.md`](docs/install-cpu.md).

## 📄 License

Code under **MIT** (see [`LICENSE`](LICENSE)); Academy course materials under
**CC BY 4.0** (rationale: [ADR-0002](docs/ADR/0002-license-selection.md)).

---

<div align="center">

*Scopone: where hidden information meets honest engineering.*

</div>