# ADR-0010 — Lab: DQN over candidate actions with team reward

Status: **Accepted** (independent review PASS on `62c53d9`, notes N1–N3
fixed in revision R1 `2183551`; review PASS and human sign-off 2026-12-01:
"Review PASS, ADR-0010 approvato")
Date: 2026-12-01 (proposed and accepted)

## Context

P08 (PRD §4) asks for a DQN with candidate actions, team reward, replay and
coherent transitions, compared with frozen baselines. CP08: training
reproducible on CPU, at least 3 training seeds, a report of quality and
timings, no improvement promised without evidence.

PRD §2 fixes the shape: "RL con transizioni fra turni dello stesso agente,
reward di squadra"; CPU is the mandatory base path; seed, hash, config,
versions and budget must be logged. The runtime scores `observation +
candidate move` rows (ADR-0005/0007); the lab already has a didactic NumPy
MLP in the builder layout and a contained comparison (ADR-0009). Self-play
and partner/opponent pools are P09, the official statistical protocol P10.

## Decision

- **Q-network = runtime scorer.** `Q(s, a) = MLP(encode(obs, a))` on the
  official `asso-canonical@0.1.0` row, using `asso.lab.numpy_net` (builder
  layout, float32). Greedy action = first maximum in canonical order, i.e.
  the runtime `select_index` rule; export goes through the same
  `mlp_model` + `write_package` path as P07 (`asso.lab.rl_export`), so an
  exported DQN is a validated `.asso` by construction. NumPy only: no torch
  dependency for RL.
- **Generic backprop hook.** `NumPyMlp.loss_and_grad_from_scores(rows,
  score_loss)` exposes the existing explicit backward pass for any loss
  defined on the scores (additive; the imitation path is unchanged).
- **Episode = one hand** (`asso-dqn-0.2.0`). Deal seed
  `deal_seed_base + episode - 1` with the frozen SplitMix64 stream at
  `hand_number = episode` (dealer rotates, so the leading team alternates
  A, B, A, B). The learner team follows the period-4 schedule
  `A, A, B, B` (`learner_team_for`), so in every block of four episodes
  each team is the learner twice — once leading, once not — and every
  episode records `learner_leads`. It faces one **frozen** baseline
  (Random/Greedy/Classic, `asso-baselines-0.2.0`). The hand is played
  through `MultiAgentAdapter` with fresh agents per seat and hand and one
  `AgentLifetimeGuard` for the run, then re-verified with `verify_record`.
- **Transitions `asso-transition-0.1.0`.** For each learner seat, decision
  `k` → the **same seat's** decision `k+1` (move `+4`); the tenth decision is
  terminal. `state_row` = encoder row of the chosen action; `next_rows` =
  rows of all legal actions of the next decision (canonical order). The
  contract is enforced in `Transition.__post_init__` and `seat_transitions`
  (non-consecutive moves, wrong count, out-of-range choice, reward on a
  non-terminal step, terminal too early, shape/finiteness/dtype errors are
  rejected). Every `Transition` takes **detached, read-only float32
  snapshots** of its arrays at construction, so neither the trainer nor a
  direct API caller can mutate stored experience through an array it still
  holds. Opponent decisions are never
  stored; rows only ever encode the acting seat's observation (ADR-0005).
- **Team reward `asso-team-reward-0.1.0`.** 0 on every non-terminal
  transition; on the terminal one `hand_points[mine] - hand_points[theirs]`
  (PRD §5 primary unit), identical for both partners. No shaping.
- **Learning.** Fixed-capacity ring replay buffer, uniform sampling without
  replacement; target `y = r + gamma * (1 - done) * max_a' Q_target(s', a')`
  over the next decision's legal actions; Huber loss; plain SGD; target
  network re-copied every `target_sync_updates` updates; linear ε schedule
  over `epsilon_decay_episodes` *intervals*: `epsilon(1) = start`,
  `epsilon_end` first reached at episode `epsilon_decay_episodes + 1`
  (default 401) and held afterwards.
  Updates start once the buffer holds `max(warmup, batch)` transitions.
- **Seeds.** Weights: PCG64(`seed`); exploration: PCG64(`seed + 2_000_003`);
  replay sampling: PCG64(`seed + 3_000_017`); opponent: baseline seed
  `opponent_seed`. Training deal seeds must stay below `2**64` (RNG alias
  domain, ADR-0009).
- **Development evaluation.** Before training, every `eval_every` episodes
  and at the end, the greedy network (a frozen snapshot, in-process — the
  weights are the trainer's own) plays the frozen `asso-paired-dev-0.2.0`
  harness against `eval_opponent` on `eval_seeds`. Evaluation seeds must be
  disjoint from the training deal seeds (config rejects overlap). Supplied
  `.asso` files are compared only through the contained
  `development_comparison` (ADR-0009).
- **Record and reproducibility.** `DqnResult` carries config, per-episode
  records (deal seed, learner team, ε, team reward, transitions, updates,
  mean loss), evaluations, update/sync counts, weights digest, timings
  (play/update/eval) and the environment fingerprint. `digest()` excludes
  wall-clock fields and the environment (ADR-0009 boundary): identical
  numbers are promised for the same environment and the same completed
  episode count. A soft `time_budget_s` stops between episodes.
- **Multi-seed summary.** `seed_summary` accepts only runs differing by the
  training seed and reports initial/final development means, mean, sample
  std, min, max — descriptive.
- **CLI.** `python -m asso.lab rl` trains, exports, writes the run log and
  prints a JSON summary (exit codes 0/1/2 as the other lab commands).

## Alternatives considered

- **Global-state transitions (next state after any player's move).**
  Rejected: the PRD asks for transitions between turns of the same agent;
  other seats' moves are part of the environment.
- **Per-seat individual reward (own captures).** Rejected: the game and the
  PRD score teams; individual rewards would teach competing with the partner.
- **Reward shaping (captures, scope during the hand).** Deferred: a visible
  learner exercise (Academy day 6), not the reference contract.
- **Self-play / learner vs learner.** Out of scope: P09 (pools, checkpoints).
- **PyTorch DQN.** Not needed: the NumPy network is fast enough on CPU
  (~0.2 s/episode) and keeps the RL path free of the optional extra.
- **Double DQN, prioritized replay, n-step returns.** Not adopted in the
  reference contract to keep it small and auditable; possible learner
  optimisations.

## Consequences

- RL runs on the base install (NumPy + runtime extra for export).
- Every trained DQN is a regular `.asso` and plays through the same isolated
  worker, budgets and conformance kit as any other model.
- Development curves can be produced in a course session (600 episodes ≈
  2–4 min per seed on the development laptop; see `reports/P08-rl.md`).
- Results are environment-scoped (float arithmetic/BLAS) and descriptive;
  the development evaluation uses few seeds and is not the P10 protocol.

## Revision history

| Round | Reviewed HEAD | Outcome | Change |
|---|---|---|---|
| Final gate 2026-12-01 | `2183551` (R1) | Review PASS + human sign-off | ADR accepted with the R1 contract (`asso-dqn-0.2.0`) |
| Review 2026-12-01 | `62c53d9` | PASS, notes N1–N3 (non-blocking) | R1: N1 learner-team schedule decoupled from the lead (period 4, `learner_leads` recorded, trainer `asso-dqn-0.1.0` → `0.2.0`, reference evidence regenerated); N2 transitions own detached read-only snapshots (caller-mutation regression); N3 ε boundary documented as intervals and pinned by a test (formula unchanged) |

## Accepted limits

- No strength or improvement claim anywhere; development numbers only.
- Opponents are frozen baselines only; partners are the learner itself.
- The canonical encoder has no ordered history (v0.1.0); memory is P09.
- Strict isolation for contained comparisons is Linux-only (ADR-0007).
