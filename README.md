# ASSO AI Championship

A professional 80-hour course (10 days × 8 hours) for programmers without ML
background. Each learner builds an original decision model for the scientific
scope, trains it, exports it and races it in tournaments — with no promise of
reaching human-expert level. The course evaluates understanding and method,
beyond raw play strength. See `docs/PRD.md` for the full product requirements.

## Academy

[Days 1–5](academy/README.md) cover the first 40 hours, from a random agent to
a playable supervised model. The [instructor guide](academy/teacher/README.md)
explains how to distribute the learner kit and run the Rookie and Neural Cups.

## Repository layout

```
src/asso/{engine,protocol,sdk,runtime,lab,bench,arena}/  # core code (packages)
web/        # Arena UI (Angular)                          — step P12
academy/    # Course content (10 days of material)        — steps P14/P15
tests/      # pytest suite
docs/       # PRD, ADR/, steps/, review/
experiments/# research artefacts (not shipped)
infra/      # Docker / CI / rollout (step P13)
reports/    # per-step evidence reports (committed)
```

## Workflow (per PRD §3)

Each step follows: `TODO → IN_PROGRESS → WAITING_INDEPENDENT_REVIEW →
APPROVED → DONE` (`BLOCKED` for impediments). One agent implements, another
verifies independently. Merge only after an independent review PASS and human
sign-off of scope/contracts/thresholds. Branches are per-step
(`p00-bootstrap`, `p01-rules`, …); main is protected; no secrets in the repo.

See `AGENTS.md` for the common contract and `BACKLOG.md` for the roadmap.

## Dev environment

Requires Python ≥ 3.12 (current dev setup: 3.14).

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"    # dev deps pinned in pyproject.toml
.venv/Scripts/python -m pytest                      # test suite
.venv/Scripts/python -m ruff check .                 # lint
.venv/Scripts/python -m ruff format --check .        # format
.venv/Scripts/python -m mypy                         # type check (strict)
```

## CLI and REST server (P06)

```bash
asso inspect model.asso                 # declared facts only, no inference
asso validate model.asso --json        # parity + isolated smoke hand
asso play --seat 1 --opponents classic # one hand, stdin for the client seat
asso match --team-a model.asso --team-b classic --seed 1
asso bench model.asso --observations 64  # latency only, no strength claim
asso serve --token "$ASSO_API_TOKEN" --port 8765
```

`serve` exposes `/health` (public), `/v1/metrics`, `/v1/sessions[/{id}]`,
`/v1/sessions/{id}/decision`, `/v1/sessions/{id}/reset` and
`/v1/inference/score`, all behind a static bearer token with per-session and
per-request quotas. Models run only in the P05 isolated worker (strict on
Linux; `--diagnostic` elsewhere is never certified). Sessions live in memory:
the Arena's persistent backend is P11. `serve` is for local/didactic use;
expose it only behind a reverse proxy that terminates TLS and limits
connections and request-header reads. Contracts:
`docs/ADR/0008-cli-and-rest-server.md`.

## Lab: datasets, supervised training, export (P07)

The supervised pipeline runs on CPU only. The didactic NumPy trainer is
available with the base install; the optional PyTorch trainer needs the
`lab` extra (CPU wheels come from the official PyTorch index):

```bash
python -m pip install -e ".[dev,lab]" \
    --extra-index-url https://download.pytorch.org/whl/cpu

python -m asso.lab generate --out data.assodset --hands 200 --teacher classic
python -m asso.lab train --data data.assodset --backend numpy \
    --out-model model.asso --epochs 20 --hidden 64 32
python -m asso.lab train --data data.assodset --backend torch \
    --out-model model-torch.asso --epochs 4 --lr 0.001
python -m asso.lab compare --model model.asso --against classic --seeds 32
python -m asso.lab compare --model model.asso --against classic --diagnostic
```

`generate` plays seeded deals with a frozen baseline teacher and stores, for
every decision, the canonical encoder rows of all legal moves plus the
teacher's choice; the deterministic container carries the digest of its
versions, configuration, per-hand **deal identities** (canonical 40-card
partition + dealer) and content. Deal seeds live in `0 <= seed < 2**64`
(the frozen RNG normalises modulo `2**64`, so larger seeds would alias), and
datasets reject duplicated deals even under renamed labels.

`train` splits **by hand and by deal** (`asso-imitation-0.3.0`, zero
overlap, and every hand's rows are replayed/re-encoded against its deal so
copied samples cannot be relabelled), trains, exports a validated `.asso` package through the P05 builder
and writes the per-epoch metrics, the split's hand keys/deal ids and an
environment fingerprint to `<out-model>.train.json`. `compare` runs the
development paired harness against Random/Greedy/Classic **in the isolated
worker** with the effective manifest/runtime budget: strict by default
(fails closed where certified containment is unavailable — Linux-only,
ADR-0007), `--diagnostic` for an explicit uncertified run, and the summary
reports backend, isolation mode, budgets and worker pid. Numbers are
descriptive only, never a strength claim (the official statistical protocol
is P10). Reference run and limits: `experiments/p07/reference_run.py`,
`reports/P07-lab-supervised.md`; contracts:
`docs/ADR/0009-lab-datasets-and-training.md`.

## Lab: reinforcement learning (P08)

DQN over candidate actions, NumPy only (no extra needed): the Q-network is
the runtime scorer `Q(s, a) = MLP(encode(obs, a))`, so the trained model
exports to a validated `.asso` with no conversion.

```bash
python -m asso.lab rl --out-model dqn.asso --opponent classic --episodes 600 --seed 0
python -m asso.lab compare --model dqn.asso --against classic --seeds 32
```

One episode is one hand against a **frozen** baseline; transitions link a
seat's decision to the **same seat's** next decision (four moves later) and
the terminal **team reward** (hand-point difference) is shared by both
partners; replay buffer, target network and ε-greedy exploration are all
seeded, so a run is reproducible on the same environment (run digest
excludes timings). Greedy development evaluations run on seeds disjoint from
the training deals. Numbers are descriptive, never a strength or improvement
claim (P10 owns the protocol). Reference run on 3 training seeds and limits:
`experiments/p08/reference_run.py`, `reports/P08-rl.md`; contracts:
`docs/ADR/0010-lab-reinforcement-learning.md`.

## Lab: self-play, pools and public memory — ASSO Zero (P09)

```bash
python -m asso.lab selfplay --out-model zero.asso --memory on --episodes 600 --seed 0
python -m asso.lab selfplay --out-model zero-nomem.asso --memory off --episodes 600 --seed 0
```

The learner (the P08 DQN) plays with and against a pool: itself, a frozen
snapshot of its latest weights, frozen checkpoints and the Random/Greedy
baselines (Classic is held out). `--memory on` uses the official public-memory
encoder `asso-memory@0.1.0` (canonical row + cards played by each relative
seat), which the runtime computes like the canonical one, so the exported
`.asso` plays everywhere. The mixed evaluation (`asso.lab.mixed_evaluation`)
pairs the learner with partners and against opponents that training never
saw, next to the partner's own clone reference. Descriptive numbers only.
Reference run and limits: `experiments/p09/reference_run.py`,
`reports/P09-selfplay.md`; contracts: `docs/ADR/0011-selfplay-pools-memory.md`.

## Official bench (P10)

```bash
python -m asso.bench protocol                       # frozen protocol + digest
python -m asso.bench run --mode clone --entrant c=baseline:classic \
    --entrant g=baseline:greedy --distributions 100 --out dev.json   # public seeds
python -m asso.bench verify dev.json                # recompute + replay
python -m asso.bench keygen --out ~/holdout.key     # owner-only; keep it OUT of the repo
python -m asso.bench plan --mode clone --entrant ... --distributions N \
    --key ~/holdout.key --pilot pilot.json \
    --ledger ledger.jsonl --out plan.json
python -m asso.bench holdout --plan plan.json --entrant ... \
    --key ~/holdout.key --ledger ledger.jsonl --out holdout.json
python -m asso.bench verify holdout.json --key ~/holdout.key --ledger ledger.jsonl
```

The protocol `asso-bench-protocol-0.1.0` is frozen and pinned by digest:
every distribution is played 8 times (4 seat/dealer rotations × team swap),
analysis is by distribution block (bootstrap 95% CI, sign-flip permutation
test, Holm), sizing comes from a 1000-distribution development pilot, and
Elo ratings (draw = 0.5) are kept separate for clone and mixed. Tuning uses
the public development seeds; the reserved holdout seeds derive from a
private key, and a hash-chained ledger allows each frozen plan to run once
and each model hash to be evaluated once per holdout key (the plan is
claimed before the first play, under a ledger lock). A report counts as
certified only when `verify` confirms it against the ledger and replays
it. Packages run in
the isolated worker under the protocol budgets; a broken move is a technical
forfeit with audit, never a fallback. Reference run and limits:
`experiments/p10/reference_run.py`, `reports/P10-bench.md`; contracts:
`docs/ADR/0012-official-bench-protocol.md`.

## License

MIT for code (see `LICENSE`); Academy course materials default to CC BY 4.0
(see `docs/ADR/0002-license-selection.md`).
