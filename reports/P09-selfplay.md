# Report P09 — Self-play e cooperazione (ASSO Zero)

Status: **APPROVED** — independent review PASS on `b3c36b9` (no blocking
findings), notes N1–N3 fixed in R1 `1714cdc`; final gate 2026-12-01: review
PASS and human sign-off ("Review PASS, ADR-0011 approvato"); ADR-0011
**Accepted** (amends ADR-0005/0007 additively).

| Field | Value |
|---|---|
| Step | P09 — Self-play e cooperazione (PRD §4, CP09) |
| Branch | `p09-selfplay` (from `main` @ `8cf4a67`); code `5a41c18`, evidence `b3c36b9` |
| Dependencies | P08 DONE (merge `a955172`, ADR-0010 Accepted) |
| Contracts | `asso-memory@0.1.0`, runtime `OFFICIAL_ENCODERS`, `asso-selfplay-0.1.0`, `asso-mixed-dev-0.1.0` |
| Environment | Windows 11 (AMD64), CPython 3.14.0, NumPy 2.5.5, BLAS thread vars unset |

## Scope delivered

- **Public memory** `asso-memory@0.1.0` (SDK): canonical row + cards played
  by each relative seat (417 features); stateless, derived from the public
  history only; spec digest pinned.
- **Runtime encoder registry** (additive): packages may declare
  `asso-canonical@0.1.0` (default) or `asso-memory@0.1.0`; validation,
  parity, isolated worker, match/bench/REST all use it through the pipeline.
  Canonical packages unchanged byte for byte.
- **ASSO Zero self-play** `asso-selfplay-0.1.0`: partner pool
  `self, latest, checkpoint, random, greedy`, opponent pool
  `latest, checkpoint, random, greedy`, frozen read-only checkpoints every 100
  episodes (pool of 5), balanced learner-team schedule, P08 DQN machinery.
- **Mixed evaluation** `asso-mixed-dev-0.1.0` with held-out partners and
  opponents and a clone reference; `check_held_out` enforces ≥ 3 + 3.
- CLI `python -m asso.lab selfplay --memory on|off`; export of memory
  packages; reference run with history ablation.
- DQN agents parametrised by encoder (default canonical): the P08 reference
  digest reproduces unchanged (see "P08 regression").

Out of scope: official statistical protocol, ratings, reserved seeds (P10);
recurrent/GRU memory (P1).

## Commands and outcomes

| Command | Outcome |
|---|---|
| `.venv/Scripts/python -m ruff check .` | All checks passed |
| `.venv/Scripts/python -m ruff format --check .` | all files formatted |
| `.venv/Scripts/python -m mypy` | Success: no issues found in 116 source files |
| `.venv/Scripts/python -m pytest` (full) | **933 passed, 4 skipped** (1184.7 s — run right after the reference summary, machine loaded) |
| `reference_run.py arm --encoder memory` / `canonical` (parallel) | exit 0 |
| `reference_run.py summary` | exit 0 (P08 regression identical) |

New tests (positive / negative / regression):

- `tests/test_sdk_memory_encoder.py` — layout and pinned spec digest; rows =
  canonical rows + played-by block, re-derived from history; relative seats;
  **non-interference** under hidden-hand redistribution (960 comparisons);
  empty history; duplicate candidates rejected.
- `tests/test_runtime_memory_encoder.py` — registry; canonical manifest
  unchanged; memory package round-trip, validation/parity and legal play;
  memory pipeline with ops; unknown encoder, wrong/foreign spec digest,
  encoder.json vs manifest mismatch, wrong input width rejected.
- `tests/test_lab_selfplay.py` — 16 config negatives; full small cycle
  (checkpoints at 4/8/12, checkpoint never drawn before one exists, learner
  seats/transition counts, leads balance); every pool kind drawn and Classic
  never; reproducibility and seed sensitivity; result validation; **state
  separation**: read-only checkpoints (update raises), checkpoint copies its
  source, agents never reused, only learner seats store transitions, rows
  re-derived from the verified log with the memory encoder, team reward
  recomputed; export valid with in-process/exported action-log parity;
  canonical ablation twin; time budget.
- `tests/test_lab_mixed_eval.py` — held-out checks (leak, < 3, duplicates);
  counts and delta definition; L = P gives delta 0 (regression); clone
  references cancel on a symmetric grid and per-partner cooperation is
  reported; negative inputs; reused agent objects refused.
- `tests/test_lab_selfplay_cli.py` — end-to-end with memory on/off, four
  invalid configs (exit 1, no model written), usage error (exit 2).

## CP09 evidence (reference run)

Config: `SelfPlayConfig()` defaults — 600 episodes, MLP (64, 32) relu, lr
0.01, gamma 1, batch 64, buffer 8192, 8 updates/episode, target sync 50,
epsilon 1 → 0.05 over 400 intervals, checkpoint every 100 (pool 5),
development curve vs Greedy (training-pool member) on seeds 600..631.
Training seeds 0, 1, 2 per arm. The two arms ran as **two parallel
processes**, so timings are inflated relative to a sequential run.

### Full cycle and reproducibility

Every run: 600 episodes, checkpoints at 100…600, learner leads 300/600
hands, ~4 640 updates, ~7 200 transitions, all six pool kinds drawn
(e.g. memory seed 0 partners self 123 / latest 125 / checkpoint 99 /
random 126 / greedy 127). Pool draws are identical across arms for the same
seed (shared pool stream), so the ablation is matched.

Memory seed 0 repeated: run digest `19112cad…ac0e912`, identical digest and
weights (`identical_run_digest: true`, `identical_weights: true`).

### Development curve vs Greedy (mean diff per hand, 64 hands)

| arm / seed | ep 0 | 200 | 400 | 600 |
|---|---|---|---|---|
| memory 0 | −4.250 | −1.406 | −0.219 | −0.734 |
| memory 1 | −4.172 | −1.984 | −1.141 | +0.188 |
| memory 2 | −6.203 | −2.375 | −0.828 | −1.453 |
| canonical 0 | −4.812 | −2.312 | −2.141 | −1.266 |
| canonical 1 | −4.484 | −1.750 | −1.078 | +0.062 |
| canonical 2 | −5.547 | −3.812 | −0.609 | −0.375 |

### Held-out partners/opponents and mixed evaluation

Training members: `checkpoint, greedy, latest, random, self`. Held out (4
partners × 4 opponents, `check_held_out` PASS): `classic`,
`p07-supervised`, `p08-dqn-seed1`, `p08-dqn-seed2` (repository-built
packages, trusted in-process). Deals 700..711 (12), 4 arrangements per
deal for L+P and 2 for the clone reference P+P: 768 learner hands per run.

Mean learner difference over the 16 pairs (L+P vs O+O):

| arm | seed 0 | seed 1 | seed 2 | mean ± std |
|---|---|---|---|---|
| memory | +0.020 | −1.062 | −0.441 | −0.495 ± 0.543 |
| canonical | −0.793 | −0.383 | −0.612 | −0.596 ± 0.206 |

Cooperation delta **per partner** (mean over opponents and seeds, ± std
across seeds): what replacing one copy of the partner by ASSO Zero changes.

| partner | memory | canonical |
|---|---|---|
| classic | −1.062 ± 0.504 | −1.118 ± 0.267 |
| p07-supervised | −1.670 ± 0.390 | −1.788 ± 0.402 |
| p08-dqn-seed1 | +0.042 ± 0.738 | −0.161 ± 0.416 |
| p08-dqn-seed2 | +0.712 ± 0.606 | +0.684 ± 0.290 |

Reading note: because partners and opponents are the same set, the clone
references of (P, O) and (O, P) cancel over the grid, so the grand-mean
cooperation delta equals the grand-mean learner difference by construction
(tested). Cooperation must be read per partner.

### History ablation (memory − canonical)

- Mixed mean learner per seed: +0.813, −0.680, +0.171 (mean +0.101,
  std 0.749).
- Contained vs Classic (64 hands, isolated worker): memory −1.349 ± 0.750,
  canonical −1.682 ± 0.509.
- Final development curve vs Greedy: memory −0.667 ± 0.822, canonical
  −0.526 ± 0.677.

**Interpretation limits.** The seed-to-seed spread is larger than every
memory−canonical difference and the signs disagree across metrics: these
runs show **no consistent descriptive advantage** for the public-memory
block, and the evidence is **inconclusive** (review N3). No inferential test
or power analysis was run, so this does not establish the absence of an
effect nor practical equivalence. The wider first layer (417 vs 257 inputs)
also changes the parameter count and the seeded initialisation, so the
comparison is an end-to-end feature ablation, not an isolated causal
estimate of the public information alone. Replacing Classic or the P07 model with ASSO Zero lowers the team
result; replacing a P08 DQN partner is neutral to slightly positive.
Nothing here is a significance test or a strength claim (official protocol
P10).

### Packages and runtime

| arm / seed | `.asso` SHA-256 | run digest | parity max abs | contained vs Classic |
|---|---|---|---|---|
| memory 0 | `3ad008c2…` | `19112cad…` | 1.43e-06 | 24/2/38, −0.594 |
| memory 1 | `a7417e9b…` | `d64cb669…` | 1.67e-06 | 22/4/38, −1.359 |
| memory 2 | `44d47b33…` | `a64a5b53…` | 1.43e-06 | 18/6/40, −2.094 |
| canonical 0 | `c8bf6069…` | `cbcd03e2…` | 9.54e-07 | 15/4/45, −2.250 |
| canonical 1 | `5347cc79…` | `16c6865b…` | 9.54e-07 | 25/5/34, −1.266 |
| canonical 2 | `eb6b524d…` | `460aea14…` | 7.15e-07 | 21/4/39, −1.531 |

All six: `validate_package(strict=False)` valid, NumPy/ORT argmax agreement
1.0 within tolerance, conformance PASS (4 hands / 160 decisions). Memory
packages declare `manifest.encoder.id = asso-memory@0.1.0` and run through
the isolated worker (diagnostic on this Windows host, `certified: false`;
strict is Linux-only). Full hashes are in `experiments/p09/reference-*.json`.

### Timings (two parallel processes)

Training 132–186 s per run (play 81–111 s, updates 15–30 s, curve
evaluations 35–45 s); mixed evaluation 140–169 s per learner; repeat of
memory seed 0 247 s.

### P08 regression

`summary` re-trained the P08 default seed 0 after the DQN agents were
parametrised by encoder: run digest `e0a634ea…fa7882`, **identical** to the
committed P08 reference.

## Review notes and dispositions (R1)

Independent review on `b3c36b9` (`docs/review/P09-selfplay.md`, commit
`55b265f`): **PASS**, no blocking findings; three non-blocking notes, all
fixed:

- **N1 empty memory batches declared 257 features** — `EncodedBatch` now
  carries the producing encoder's `width` (`asso-memory@0.1.0` → 417), `dim`
  returns it also for empty batches, and construction rejects misaligned or
  wrong-width rows. Regressions: empty canonical/memory batches, an idle
  seat's observation (no legal candidates), inconsistent batches.
- **N2 generic mixed API implied held-out status** — `mixed_evaluation`
  records `held_out_checks = None` and a note saying held-out status is NOT
  verified; the new CP09 entry point `held_out_evaluation` requires the
  training members and the training-deal predicate, runs `check_held_out`
  and the deal check, and records them (name-based basis stated). The
  reference run uses it. The mixed evidence was **re-run from the unchanged
  exported packages** (`reference_run.py remix`): all 6 learners reproduce
  identical per-pair numbers; only digests and the recorded checks change
  (new digests in `experiments/p09/remix-*.log`). No retraining was needed.
- **N3 ablation wording** — the report and backlog now say "no consistent
  descriptive advantage; inconclusive", and state that this neither shows an
  effect nor its absence and that the wider first layer makes it an
  end-to-end feature ablation.

R1 verification: suite **937 passed / 4 skipped** (451.8 s), ruff check/format
and mypy (116 files) green.

## Dependencies and secrets

No new dependency. No secrets added.

## Limits

- Descriptive development numbers; few seeds (3) and deals (12 mixed, 64
  curve/contained); no CIs (P10).
- Held-out agents are few and correlated (P07/P08 lineage) and run
  in-process (trusted, repository-built).
- The ablation is inconclusive at this budget (3 seeds, 12 mixed deals, no
  inferential test); it neither shows an advantage nor the absence of one.
- Results are environment-scoped; strict isolation Linux-only.
- CI: branch pushed (code `5a41c18`, evidence `b3c36b9`); run `46652677651` on
  `b3c36b9` success (Quality 3.12/3.14 on Linux — strict-isolation tests
  included — Secret scan, Dependency inventory).
