# Report P08 — Reinforcement learning

Status: **WAITING_INDEPENDENT_REVIEW** (PASS is not declared by the
implementer). ADR-0010 **Proposed**.

| Field | Value |
|---|---|
| Step | P08 — Reinforcement learning (PRD §4, CP08) |
| Branch | `p08-rl` (from `main` @ `207f17b`); code `6865c3f`, evidence `535a797` |
| Dependencies | P07 DONE (merge `4d6a6c4`, ADR-0009 Accepted) |
| Contracts | `asso-dqn-0.1.0`, `asso-transition-0.1.0`, `asso-team-reward-0.1.0` |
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
| `.venv/Scripts/python -m pytest tests/test_lab_dqn.py tests/test_lab_rl_cli.py` | 71 passed (64 + 7) |
| `.venv/Scripts/python -m pytest` (run 1) | **869 passed, 4 skipped** (336.8 s) |
| `.venv/Scripts/python -m pytest` (run 2, machine loaded) | 868 passed, 1 failed, 4 skipped — see "Flaky observation" |
| `.venv/Scripts/python -m pytest` (run 3) | **869 passed, 4 skipped** (356.8 s) |
| `.venv/Scripts/python experiments/p08/reference_run.py` | exit 0 (log: `experiments/p08/reference-run.log`) |

New tests: 71 (`tests/test_lab_dqn.py` 64, `tests/test_lab_rl_cli.py` 7):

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

## CP08 evidence (reference run)

Config: `DqnConfig()` defaults — 600 episodes vs frozen **Classic**, MLP
(64, 32) relu, lr 0.01, γ 1.0, batch 64, buffer 8192, warmup 256, 8 updates
per episode, target sync 50, ε 1.0 → 0.05 over 400 episodes, Huber δ 1.0,
evaluation every 100 episodes on seeds 500..531 (64 paired hands) vs Classic.

### Reproducibility (CPU)

Seed 0 repeated: run digest `e64752cf…fa9521` and weights
`475adb20…0031e` **identical** (`identical_run_digest: true`,
`identical_weights: true`). Environment-scoped, as in ADR-0009.

### Three training seeds — development evaluation vs Classic (mean diff per hand)

| seed | ep 0 | 100 | 200 | 300 | 400 | 500 | 600 |
|---|---|---|---|---|---|---|---|
| 0 | −6.609 | −7.656 | −5.688 | −2.734 | −1.562 | +0.359 | −0.750 |
| 1 | −6.016 | −6.219 | −4.062 | −3.438 | −0.734 | −0.438 | −0.484 |
| 2 | −7.828 | −7.250 | −3.703 | −2.719 | −1.922 | −1.688 | −0.891 |

Seed summary (final): mean −0.708, sample std 0.206, min −0.891, max −0.484
(initial: −6.609 / −6.016 / −7.828). Learning curves are not monotone
(seed 0: +0.359 at 500 then −0.750).

### Contained comparison vs frozen baselines (dev seeds 200..231, 64 hands, W/D/L, mean diff)

Isolated worker, **diagnostic** mode (strict isolation is Linux-only,
ADR-0007), `certified: false`.

| seed | Random | Greedy | Classic |
|---|---|---|---|
| 0 | 59/1/4, +4.625 | 33/2/29, −0.281 | 24/3/37, −1.172 |
| 1 | 57/4/3, +4.719 | 21/7/36, −2.141 | 27/3/34, −0.406 |
| 2 | 56/4/4, +4.969 | 23/5/36, −1.266 | 27/2/35, −1.109 |

Descriptive comparison with the previous model (P07 supervised, trusted
in-process, both packages built here): DQN seed 0 vs supervised 23/3/38,
mean diff −1.609.

**Interpretation limits.** These are descriptive development numbers on 32
deals. They show the pipeline learns something measurable against the
untrained network, but do **not** show superiority over Classic, Greedy or
the supervised model, and no improvement is claimed (official protocol P10).

### Packages

| seed | `.asso` SHA-256 | run digest | weights SHA-256 |
|---|---|---|---|
| 0 | `deeae9c6…006837` | `e64752cf…fa9521` | `475adb20…0031e` |
| 1 | `85a76e09…dd015` | `a31a6b84…14e36` | `be493e6e…982bd` |
| 2 | `225f243e…e42f0` | `a91aeb34…c7675` | `8891f28a…cb0cd8` |

All three: `validate_package(strict=False)` **valid**, NumPy/ORT parity
`max_abs_diff` 9.54e-07 within 1e-5 + 1e-4·|b|, argmax agreement 1.0;
strict mode reports `IsolationUnavailable` on win32 (documented platform
fact, not a defect); `check_agent` PASS (4 hands / 160 decisions, all legal,
deterministic, stateless). `experiments/p08/reference-run.json` SHA-256
`6bf17355…faa482` (computed over the committed LF blob,
`git show <commit>:experiments/p08/reference-run.json | sha256sum`; `.asso`
files are binary, so their hashes are identical on disk and in git).

### Timings (sequential, development laptop)

| seed | total | play | update | eval | updates | target syncs | transitions |
|---|---|---|---|---|---|---|---|
| 0 | 198.4 s | 106.9 s | 39.9 s | 51.5 s | 4704 | 94 | 12000 |
| 1 | 124.3 s | 66.0 s | 15.3 s | 42.9 s | 4704 | 94 | 12000 |
| 2 | 113.6 s | 59.6 s | 14.2 s | 39.7 s | 4704 | 94 | 12000 |

Repeat of seed 0: 110.3 s. The first run was slower (machine warm-up /
background load); timings are wall-clock and excluded from digests. Mean
team reward over the last 100 training episodes (ε≈0.05): −3.53, −2.48,
−2.90; mean TD loss ≈ 0.368.

## CI

Branch pushed. Run `46622055743` on `535a797` (evidence commit, includes the
code commit `6865c3f`): **success** in Quality (Python 3.12), Quality
(Python 3.14) — Linux, strict-isolation tests included — Secret scan and
Dependency inventory. This report-only commit follows; its own run is
recorded by the reviewer.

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
- CI: branch pushed; see the CI note below.
