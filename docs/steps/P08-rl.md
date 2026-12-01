# P08 — Reinforcement learning

| Field | Value |
|-------|-------|
| ID | P08 |
| Title | Reinforcement learning |
| Status | **DONE** (independent review PASS; notes N1–N3 fixed in R1 `2183551`; human sign-off 2026-12-01; ADR-0010 Accepted; merged into `main` as `a955172`, CI `46631655660` green) |
| Depends on | P07 (DONE, merged `4d6a6c4`, ADR-0009 Accepted) |
| PRD section | docs/PRD.md §4 P08 |
| Branch | `p08-rl` |

## Prompt (agent)

```
Read the PRD, AGENTS.md, ADR and backlog; verify dependencies and commits;
implement only the assigned step; add positive, negative and regression
tests; run the test suite, lint and type check; record commands, outcomes,
hashes and limits in reports/<step>.md; update the backlog; do not declare
PASS without evidence; stop in WAITING_INDEPENDENT_REVIEW.

Implementa DQN con azioni candidate, reward di squadra, replay e transizioni
coerenti; confronta con baseline congelate.
```

## What was implemented

- `src/asso/lab/replay_buffer.py` — `asso-transition-0.1.0`: `Transition`
  (validated per-seat step, read-only arrays), `seat_transitions` (chains a
  seat's ten decisions, move `+4`, terminal team reward), `ReplayBuffer`
  (fixed-capacity ring, seeded sampling without replacement).
- `src/asso/lab/dqn.py` — `asso-dqn-0.2.0`: `DqnConfig` (validated, eval
  seeds disjoint from training deals, 64-bit seed domain), `LearnerAgent`
  (ε-greedy SDK agent recording its own decisions), `GreedyQAgent` /
  `greedy_q_factory` (frozen snapshot), `huber`, `td_targets`, `dqn_update`,
  `train_dqn` (episode = one hand vs a frozen baseline through
  `MultiAgentAdapter`, alternating learner team, team reward
  `asso-team-reward-0.1.0`, target network, development evaluations),
  `DqnResult` (digest excludes timings/environment), `seed_summary`.
- `src/asso/lab/rl_export.py` — `export_dqn_package`, declared metadata and
  model card (provenance, development curve, disclaimers).
- `src/asso/lab/numpy_net.py` — additive `loss_and_grad_from_scores`
  (generic backprop for the TD loss).
- `src/asso/lab/__main__.py` — `python -m asso.lab rl`.
- `src/asso/lab/__init__.py` — public API.
- `experiments/p08/reference_run.py` — CP08 reference run.
- Tests: `tests/test_lab_dqn.py`, `tests/test_lab_rl_cli.py`.
- ADR-0010 (Proposed), README section, this step doc, report.

## Acceptance / checkpoint

- [x] DQN with candidate actions: Q over encoder rows of each legal action,
      greedy = runtime tie-break; export parity with the in-process policy
      tested (identical action logs).
- [x] Team reward: terminal hand-point difference shared by both partners;
      re-derived independently from the verified hand log in tests.
- [x] Replay and coherent transitions: per-seat chains rebuilt from the log
      (state rows, next rows, rewards) match the stored transitions; contract
      negatives covered.
- [x] Comparison with frozen baselines: contained development comparisons
      vs Random/Greedy/Classic in the reference run (descriptive).
- [x] CP08 — reproducible on CPU (repeat run identical digest), 3 training
      seeds, quality and timing report, no improvement claim.
- [x] No scope drift: no self-play/pools (P09), no bench protocol (P10).

## Commands to run (must all be green to submit)

```bash
.venv/Scripts/python -m pytest
.venv/Scripts/python -m ruff check .
.venv/Scripts/python -m ruff format --check .
.venv/Scripts/python -m mypy
.venv/Scripts/python experiments/p08/reference_run.py
```

## Review

- Independent review 2026-12-01 (`docs/review/P08-rl.md`, reviewed HEAD
  `62c53d9`): **PASS**, no blocking findings; non-blocking notes N1 (learner
  always led), N2 (direct replay aliasing), N3 (epsilon boundary).
- Rework R1 `2183551`: N1–N3 fixed, trainer `asso-dqn-0.2.0`, evidence
  regenerated.
- **Final gate 2026-12-01: review PASS and human sign-off** ("Review PASS,
  ADR-0010 approvato"): ADR-0010 **Accepted**, P08 **APPROVED**; merge to
  `main` follows.
