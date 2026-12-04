<div align="center">

# ASSO AI Championship

**Learn AI engineering by building a teammate for Scopone Scientifico.**

Train an agent on your CPU, export it as a `.asso` model, and replay its
decisions in a four-player Italian partnership card game.

[![CI](https://github.com/pietropassantini/asso-ai/actions/workflows/ci.yml/badge.svg)](https://github.com/pietropassantini/asso-ai/actions/workflows/ci.yml)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB.svg)](pyproject.toml)
[![MIT license](https://img.shields.io/badge/Code-MIT-0E7764.svg)](LICENSE)

[Run your first hand](#quickstart) · [Explore the course](#academy) ·
[See how it works](#architecture) · [Contribute](#contributing)

</div>

[![ASSO Arena replay showing four seats, the cards on the table and move-by-move controls](docs/media/arena-replay.webp)](web/README.md)

*Replay of a completed hand from the local Rookie Cup demo. [Run the Arena demo](web/README.md#run-locally).*

Scopone Scientifico is played with 40 cards and two teams of two. Your agent
sees its own hand and the public moves, then chooses a legal action while
its partner's and opponents' hands stay hidden. The same engine drives
training, tournament play and replay, so you can trace a result back to
the moves that produced it.

## Quickstart

Install with **Python 3.12+** and play a seeded hand between the built-in
Greedy and Classic agents. The command prints the score and a replay digest.

```bash
git clone https://github.com/pietropassantini/asso-ai.git
cd asso-ai
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[runtime]"
asso play --seat-agent greedy --opponents classic --seed 23
```

On Windows PowerShell, activate with `.\.venv\Scripts\Activate.ps1` after
creating the environment. To choose the moves yourself, run
`asso play --seat 1 --opponents classic --seed 23`.

### Train and export an agent on CPU

Train a small model to imitate the built-in Classic agent. The NumPy
trainer exports `demo.asso` and writes the training log beside it.

```bash
python -m asso.lab generate --out demo.assodset --hands 24 --teacher classic --seed 45000
python -m asso.lab train --data demo.assodset --backend numpy --out-model demo.asso --epochs 3 --hidden 16
asso validate demo.asso --json
```

Package validation uses strict isolation on Linux. For a local diagnostic
on another platform, use `asso validate demo.asso --diagnostic --json`.
See [training and export](docs/ADR/0009-lab-datasets-and-training.md) for
PyTorch, development comparisons and the dataset split.

## Academy

The [80-hour curriculum](docs/PRD.md) is designed for programmers new to
machine learning. This branch includes the first **five days (40 hours)**,
with offline browser exercises, notebooks, code missions and checkpoints.
The lessons are in Italian.

| Day | Learn | Build or verify |
|---|---|---|
| [1 · Legal moves](academy/day01/lesson.md) | Observations, actions and seeded policies | A random agent with replayable hands |
| [2 · Heuristics](academy/day02/lesson.md) | Features, weights and fair comparisons | A scorer for the Rookie Cup |
| [3 · Neural networks](academy/day03/lesson.md) | Batches, activations and forward passes | A vectorized scorer checked against hand calculations |
| [4 · Learning](academy/day04/lesson.md) | Gradients, backpropagation and validation | A gradient check and a training curve |
| [5 · Imitation](academy/day05/lesson.md) | A teacher policy, dataset splits and export | A playable PyTorch model for the Neural Cup |

For the Academy preview, switch to `p14-academy` after cloning and open
`academy/teoria/index.html` in your browser. The exercises run offline.
Start with the [learner guide](academy/README.md)
or use the [instructor guide](academy/teacher/README.md) to prepare a kit
and run the classroom cups.

## Architecture

| Layer | What it does |
|---|---|
| [Engine, protocol and SDK](src/asso/) | Applies the versioned rules, generates legal moves, exposes a view for each seat and records replays. |
| [Model runtime](src/asso/runtime/) | Loads checksummed ONNX models in `.asso` archives and scores candidate moves. Official tournament models use a strictly isolated Linux worker. |
| [Training lab](src/asso/lab/) | Generates teacher datasets and supports imitation learning, DQN and self-play with public memory. |
| [Bench](src/asso/bench/) | Compares agents on paired deals and supports replay-verifiable holdout reports under a frozen protocol. |
| [Arena](web/README.md) | Runs a FastAPI and Angular tournament interface with leaderboards, model enrollment and move-by-move replay. |

The benchmark reuses the same deal across seat rotations and team swaps
so both agents play under comparable conditions. Official certification
uses reserved holdout seeds and a report verified against the ledger and
replayed under the
[frozen protocol](docs/ADR/0012-official-bench-protocol.md). The repo
includes [experiment reports](reports/) with commands, results and limits.

### Technical guides

- [CLI and local REST API](docs/ADR/0008-cli-and-rest-server.md) · inspect, validate, play, match, measure inference latency and serve.
- [Reinforcement learning](docs/ADR/0010-lab-reinforcement-learning.md) and [self-play](docs/ADR/0011-selfplay-pools-memory.md) · DQN with team rewards, opponent pools and public memory.
- [CPU and Docker setup](docs/install-cpu.md) · infrastructure for a local lab and Arena.

## Roadmap

The engine, model runtime, training lab, benchmark, Arena and infrastructure
are on `main`. The first five Academy days are under independent review
(P14). The remaining five days, integrated validation, a teaching pilot
and the Course Ready release are tracked in the [backlog](BACKLOG.md).

## Contributing

Try a hand, work through a lesson or [open an issue](https://github.com/pietropassantini/asso-ai/issues)
with the command and seed you used. For development, install the pinned
dependencies and run the checks.

```bash
python -m pip install -e ".[dev,lab,arena]" --extra-index-url https://download.pytorch.org/whl/cpu
python -m pytest
ruff check .
ruff format --check .
mypy
```

The [contributor workflow](AGENTS.md) describes how AI-assisted changes are
implemented, independently reviewed and approved by humans.

**[Star ASSO on GitHub](https://github.com/pietropassantini/asso-ai)** to follow the course as new lessons land.

## License

Code is [MIT](LICENSE). Academy material is [CC BY 4.0](docs/ADR/0002-license-selection.md).
