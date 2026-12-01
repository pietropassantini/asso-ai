# Report P08 — Reinforcement learning

Status: **APPROVED** — independent review PASS on `62c53d9` (no blocking
findings); notes N1–N3 fixed in R1 `2183551`; final gate 2026-12-01: review
PASS and human sign-off ("Review PASS, ADR-0010 approvato"); ADR-0010
**Accepted**.

| Field | Value |
|---|---|
| Step | P08 — Reinforcement learning (PRD §4, CP08) |
| Branch | `p08-rl` (from `main` @ `207f17b`); code `6865c3f`, evidence `535a797` |
| Dependencies | P07 DONE (merge `4d6a6c4`, ADR-0009 Accepted) |
| Contracts | `asso-dqn-0.2.0` (R1; was `0.1.0`), `asso-transition-0.1.0`, `asso-team-reward-0.1.0` |
| Environment | Windows 11 (AMD64), CPython 3.14.0, NumPy 2.5.5, BLAS thread vars unset |

## Scope delivered

- DQN over candidate actions: `Q(s, a) = MLP(encode(obs, a))` with the
  official encoder; greedy = runtime first-max tie-break; NumPy only.
- Per-seat transitions (decision → same seat's next decision, move `+4`;
  terminal after the 10th), terminal **team reward**
  `points_mine - points_theirs` shared by both partners.
- Seeded ring replay buffer, Huber TD loss, plain SGD, target network,
  linear ε, frozen baseline opponent, alternating learner team.
- Greedy development evaluations on seeds disjoint from training deals.
- Export to validated `.asso` (`export_dqn_package`), CLI `python -m asso.lab rl`,
  `seed_summary` across training seeds, reference run script.
- Additive `NumPyMlp.loss_and_grad_from_scores` (P07 paths unchanged).

Out of scope (not implemented): self-play, partner/opponent pools,
checkpoints pool (P09); official statistical protocol (P10).

## Commands and outcomes

| Command | Outcome |
|---|---|
| `.venv/Scripts/python -m ruff check .` | All checks passed |
| `.venv/Scripts/python -m ruff format --check .` | 111 files already formatted |
| `.venv/Scripts/python -m mypy` | Success: no issues found in 108 source files |
| `.venv/Scripts/python -m pytest tests/test_lab_dqn.py tests/test_lab_rl_cli.py` | 75 passed (68 + 7) |
| `.venv/Scripts/python -m pytest` (run 1) | **869 passed, 4 skipped** (336.8 s) |
| `.venv/Scripts/python -m pytest` (run 2, machine loaded) | 868 passed, 1 failed, 4 skipped — see "Flaky observation" |
| `.venv/Scripts/python -m pytest` (run 3) | **869 passed, 4 skipped** (356.8 s) |
| `.venv/Scripts/python -m pytest` (R1, after N1–N3 fixes) | **873 passed, 4 skipped** (401.1 s); ruff check/format and mypy (108 files) green |
| `.venv/Scripts/python experiments/p08/reference_run.py` | exit 0 (log: `experiments/p08/reference-run.log`) |

New tests: 75 (`tests/test_lab_dqn.py` 68, `tests/test_lab_rl_cli.py` 7; 4 added in R1):

- **positive**: transition chaining and reward placement; seeded sampling;
  Huber value/gradient; TD targets; generic backprop vs central finite
  differences; DQN update lowers the loss; small run curves/evaluations;
  export valid + deterministic + conformance PASS; exported policy ≡
  in-process greedy policy (identical action logs); CLI end-to-end; contained
  comparison in a separate worker pid; 3-seed summary.
- **negative**: 23 invalid configs (incl. eval/training seed overlap and the
  `2**64` alias domain), 9 transition contract violations, incoherent seat
  traces, buffer misuse, tampered result digests, bad loss functions, foreign
  seat, CLI exit codes 1/2 with no model written.
- **regression**: frozen contract versions; every stored row re-derived from
  the verified hand log (state row = acting seat's chosen candidate, next rows
  = same seat at move `+4`, terminal reward = recomputed team diff for both
  partners, no opponent transitions); reproducibility (same digest/weights)
  and seed sensitivity; digest excludes timings/environment; read-only
  experience; frozen greedy snapshot; time budget stop.

## CP08 evidence (reference run, revision R1 — `asso-dqn-0.2.0`)

The evidence below was **regenerated** after the review notes (R1). The
`0.1.0` numbers (learner always leading, see N1) are superseded and kept
only in git history (`535a797`); they must not be read as balanced-role
training.

Config: `DqnConfig()` defaults — 600 episodes vs frozen **Classic**, MLP
(64, 32) relu, lr 0.01, gamma 1.0, batch 64, buffer 8192, warmup 256, 8
updates per episode, target sync 50, epsilon 1.0 -> 0.05 over 400 intervals
(0.05 from episode 401), Huber delta 1.0, evaluation every 100 episodes on
seeds 500..531 (64 paired hands) vs Classic. Learner-team schedule
`A, A, B, B`: the learner leads **300 of 600** hands for every seed
(`learner_leads` in each run log).

### Reproducibility (CPU)

Seed 0 repeated: run digest `e0a634ea…fa7882` and weights `97f7f261…8bca7`
**identical** (`identical_run_digest: true`, `identical_weights: true`).
Environment-scoped, as in ADR-0009.

### Three training seeds — development evaluation vs Classic (mean diff per hand)

| seed | ep 0 | 100 | 200 | 300 | 400 | 500 | 600 |
|---|---|---|---|---|---|---|---|
| 0 | −6.609 | −7.812 | −3.234 | −2.047 | −1.656 | −0.078 | +0.188 |
| 1 | −6.016 | −4.531 | −1.562 | −1.156 | −0.734 | −0.547 | −0.984 |
| 2 | −7.828 | −7.328 | −4.359 | −3.344 | −1.609 | −1.484 | −1.484 |

Seed summary (final): mean −0.760, sample std 0.858, min −1.484, max +0.188
(initial: −6.609 / −6.016 / −7.828). The spread across seeds is large and
the curves are not monotone (seed 1: −0.547 at 500, −0.984 at 600).

### Contained comparison vs frozen baselines (dev seeds 200..231, 64 hands, W/D/L, mean diff)

Isolated worker, **diagnostic** mode on this Windows host (strict isolation
is Linux-only, ADR-0007), `certified: false`.

| seed | Random | Greedy | Classic |
|---|---|---|---|
| 0 | 59/3/2, +5.078 | 34/4/26, +0.625 | 27/3/34, −0.891 |
| 1 | 59/3/2, +4.734 | 28/5/31, −0.688 | 29/6/29, 0.000 |
| 2 | 56/2/6, +4.609 | 23/6/35, −0.891 | 29/2/33, −0.797 |

Descriptive comparison with the previous model (P07 supervised, trusted
in-process, both packages built here): DQN seed 0 vs supervised 28/2/34,
mean diff −1.047.

**Interpretation limits.** Descriptive development numbers on 32 deals. They
show the pipeline learns something measurable against the untrained network
but do **not** show superiority over Classic, Greedy or the supervised
model; single positive values (seed 0 vs Greedy, +0.625) are within the
seed-to-seed spread. No improvement is claimed (official protocol P10).

### Packages

| seed | `.asso` SHA-256 | run digest | weights SHA-256 |
|---|---|---|---|
| 0 | `6c2fd47a…520543` | `e0a634ea…fa7882` | `97f7f261…8bca7` |
| 1 | `26d29cc1…16d654` | `a6b36ed1…213de` | `adbd8893…a6bf` |
| 2 | `430d0e81…b25b6` | `de682db7…c6a87` | `3751ecad…e69c` |

All three: `validate_package(strict=False)` **valid**, NumPy/ORT parity
`max_abs_diff` ≤ 9.54e-07 within 1e-5 + 1e-4·|b|, argmax agreement 1.0;
strict mode reports `IsolationUnavailable` on win32 (platform fact);
`check_agent` PASS (4 hands / 160 decisions, legal, deterministic,
stateless). `experiments/p08/reference-run.json` SHA-256: see the R1 commit
(computed over the committed LF blob,
`git show <commit>:experiments/p08/reference-run.json | sha256sum`).

### Timings (sequential, development laptop)

| seed | total | play | update | eval | updates | target syncs | transitions |
|---|---|---|---|---|---|---|---|
| 0 | 120.1 s | 58.0 s | 11.2 s | 50.8 s | 4704 | 94 | 12000 |
| 1 | 85.2 s | 43.9 s | 8.4 s | 32.9 s | 4704 | 94 | 12000 |
| 2 | 73.1 s | 37.4 s | 7.4 s | 28.3 s | 4704 | 94 | 12000 |

Repeat of seed 0: 76.2 s. Mean team reward over the last 100 training
episodes (epsilon 0.05): −1.43, −0.80, −1.73; mean TD loss ≈ 0.40.

## Review notes and dispositions (R1)

Independent review on `62c53d9` (`docs/review/P08-rl.md`, commit
`0edd815`): **PASS**, no blocking findings; three non-blocking notes, all
**fixed** (none only accepted):

- **N1 learner always led the hand** — the `A, B, A, B` learner schedule
  coincided with the dealer rotation. Fix: `learner_team_for` period-4
  schedule `A, A, B, B`; `EpisodeRecord.learner_leads` recorded; trainer
  contract bumped `asso-dqn-0.1.0` → **`asso-dqn-0.2.0`** (episode records
  and digests changed); all reference artifacts regenerated. Regressions:
  40-episode balance (each team × leads/not exactly 10) and the small-run
  pattern `[True, False, False, True, True, False]`.
- **N2 direct replay API aliased caller arrays** — `Transition` now takes
  detached, read-only float32 snapshots of `state_row`/`next_rows` before
  validating (non-float32 arrays rejected instead of converted). Regression
  reproduces the reviewer probe (mutate 123/456 after `add`) and asserts the
  stored values, read-only flags and no shared memory.
- **N3 epsilon boundary** — formula unchanged; docstring and ADR state that
  `epsilon_decay_episodes` counts intervals, so `epsilon_end` is first
  reached at episode 401 by default. Regression pins `epsilon(400) =
  0.052375` and `epsilon(401) = 0.05`.

## CI

- Round 1: run `46622055743` on `535a797` success; the reviewer verified
  exact-HEAD run `46623012222` on `62c53d9` success (Quality 3.12/3.14,
  Secret scan, Dependency inventory).
- R1: the run on the R1 commit is recorded in the backlog after the push.

## Flaky observation (pre-existing, not P08)

On a second full-suite run, `tests/test_lab_cli.py::test_cli_compare_numpy_backend_and_budget_override`
(P07) failed once while the machine was loaded (suite 407 s vs 337 s); it
passes 3/3 in isolation and in run 1. The test tightens the decision budget
to 50 ms in a diagnostic NumPy worker, so it is timing-sensitive. P08 does
not touch the comparison, runtime or that test; recorded for the reviewer,
not fixed here (scope).

## Dependencies and secrets

No new dependency (NumPy + existing runtime extra). No secrets, tokens or
credentials added; generated artifacts are model weights, JSON logs and
`.asso` packages.

## Limits

- Results are environment-scoped (float arithmetic/BLAS) and conditional on
  the completed episode count.
- Opponents are frozen baselines; partners are the learner itself; no
  self-play or pools (P09). No history memory in encoder v0.1.0.
- Development evaluations use 32 deals; no CIs, no permutation tests, no
  reserved seeds (P10).
- Strict isolation unavailable on Windows: comparisons here are diagnostic,
  never certified. Linux CI runs the tests; the reference run was Windows.
- CI: see the CI section above.
