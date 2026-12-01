# ADR-0011 — Self-play, pools, checkpoints, public memory and mixed evaluation

Status: **Accepted** (independent review PASS on `b3c36b9`, notes N1–N3 fixed
in R1 `1714cdc`; review PASS and human sign-off 2026-12-01: "Review PASS,
ADR-0011 approvato"). It **amends ADR-0005 and ADR-0007 additively** — see
"Runtime encoder registry".
Date: 2026-12-01 (proposed and accepted)

## Context

P09 (PRD §4): pool of opponents/partners, checkpoints, mixed evaluation and
public memory; train "ASSO Zero". CP09: full cycle, state-separation tests,
history ablation, comparison with at least 3 partners and opponents excluded
from training.

Constraints: models are `.asso` packages whose inputs the runtime computes
from official, versioned encoders plus declarative ops — never arbitrary
Python (PRD §2, ADR-0007). The canonical encoder `asso-canonical@0.1.0`
explicitly does not encode the order/authorship of the history (ADR-0005
left "a versioned history encoder" to P08/P09). Model state is separate per
seat and hand (ADR-0005). Training is CPU, seeded and logged (ADR-0009/0010).

## Decision

### Public memory: `asso-memory@0.1.0` (SDK)

- Row = the canonical row (257, unchanged) followed by a **played-by block**:
  for each relative seat (`self, next, partner, prev`) a 40-card multi-hot of
  the cards that seat played earlier in the hand (160) — 417 features.
- Derived **only** from `observation.history` (validated by the protocol), so
  the CP03 non-interference guarantee carries over (tested with hidden-hand
  redistribution). It is **stateless**: memory lives in the observation, never
  in agent objects, so per-seat/per-hand state separation is unchanged.
- Spec digest pinned (`46be58e2…22cc2`); the spec embeds the canonical spec
  digest it extends. Encoded batches carry the encoder's width, so an empty
  memory batch still reports 417 features.
- A recurrent (GRU) memory stays optional/future (PRD §6 day 8, P1).

### Runtime encoder registry (additive amendment of ADR-0005/0007)

- `asso.runtime.OFFICIAL_ENCODERS` maps encoder id → (dim, spec digest,
  encode function): `asso-canonical@0.1.0` (257, default) and
  `asso-memory@0.1.0` (417). Both are code shipped with the runtime; packages
  still cannot bring code.
- `manifest.encoder.id` may name either; `spec_sha256` must match **that**
  encoder; `encoder.json` (same `asso-pipeline-0.1.0` schema, same ops) must
  name the manifest's encoder; without `encoder.json` the pipeline is that
  encoder's identity. Unknown ids, wrong digests and encoder/manifest
  mismatches are rejected.
- **Canonical packages are unchanged byte for byte** (same manifest fields and
  values); every P05–P08 test and artifact keeps passing. `FeaturePipeline()`
  is still the canonical identity.
- Every runtime path (validate/parity, isolated worker, match, bench, REST)
  already goes through `pipeline.encode`/`pipeline.dim`, so memory packages
  are validated, contained and budgeted exactly like canonical ones.

### Self-play: `asso-selfplay-0.1.0` (ASSO Zero)

- Learner = the P08 candidate-action DQN (transitions, team reward, replay,
  Huber TD, target network, ε schedule — ADR-0010 unchanged), on a selected
  official encoder (default memory).
- **Pool members**: `self` (partner only: the learner on both team seats),
  `latest` (read-only snapshot of the online net at episode start),
  `checkpoint` (uniform among the newest `pool_size` frozen checkpoints),
  baselines `random`/`greedy`/`classic`. Defaults: partners
  `self, latest, checkpoint, random, greedy`; opponents
  `latest, checkpoint, random, greedy`; **`classic` is held out**.
- Per episode (one hand): balanced learner-team schedule (P08 R1), partner and
  opponent drawn from a seeded PCG64 stream (`seed + 4_000_037`); both
  opponents are the same member; with a non-`self` partner the learner seat is
  drawn among the team's two seats. An empty checkpoint pool removes that kind
  from the draw (never a silent substitute).
- **Checkpoints** every `checkpoint_every` episodes: weights copied into
  read-only arrays with a digest; any update attempt raises; the result
  records every checkpoint (episode, digest).
- **State separation**: fresh agent per seat and hand under one
  `AgentLifetimeGuard`; only learner seats record transitions; frozen members
  share read-only weights only; transitions are re-derived from the verified
  hand log with the memory encoder in tests.
- **Development curve** vs a *training-pool* baseline (`greedy`) on seeds
  disjoint from training; held-out agents are never used during training or
  for selection.

### Mixed evaluation: `asso-mixed-dev-0.1.0`

- For each (partner P, opponent O) and deal: learner L with P against `O+O` in
  four arrangements (team A/B × L on first/second team seat); clone reference
  `P+P` vs `O+O` in both orientations on the same deals;
  `cooperation_delta = mean(L+P) − mean(P+P)`.
- `check_held_out` refuses partners/opponents the training could draw and
  requires ≥ 3 of each (CP09); evaluation deals must not overlap training.
  The CP09 entry point `held_out_evaluation` runs both checks and records them
  in the result (`held_out_checks`); the generic `mixed_evaluation` grid
  records none and says held-out status is not verified. Checks are
  name-based: callers map each name to the agent/package it claims.
- Reference held-out set: Classic, the P07 supervised model, the P08 DQN
  models of seeds 1 and 2 (repository-built packages, trusted in-process).
- Descriptive only: no CIs, permutation tests or ratings (P10).

### History ablation

Same config and seeds, `encoder = asso-memory@0.1.0` vs
`asso-canonical@0.1.0`; compared on the development curve, the contained
comparison vs Classic and the mixed evaluation. Reported per seed; the
difference is descriptive, not a significance test.

## Alternatives considered

- **Memory computed in the lab only** (not exportable): rejected — tournament
  models are `.asso` and the runtime must compute their inputs.
- **Recurrent state inside agents**: rejected for the reference contract —
  needs per-seat/hand state in the runtime and ONNX recurrence (P1).
- **Letting packages ship their own feature code**: rejected (PRD §2).
- **A new pipeline version for the memory encoder**: unnecessary — the
  `encoder` field already names the encoder; the op schema is unchanged.
- **Held-out set from baselines only**: only Classic would remain; CP09 needs
  ≥ 3, so earlier-step models are used.

## Consequences

- The runtime now carries two official encoders; adding a third is a new ADR.
- Memory packages are larger (417-wide first layer) and slightly slower to
  encode; still far within the 100 ms decision budget.
- Self-play is CPU-bound in Python encoding: ~0.3–0.5 s per episode on the
  development laptop; the reference run uses 600 episodes per seed.

## Revision history

| Round | Reviewed HEAD | Outcome | Change |
|---|---|---|---|
| Final gate 2026-12-01 | `1714cdc` (R1) | Review PASS + human sign-off | ADR accepted with the R1 contract |
| Review 2026-12-01 | `b3c36b9` | PASS, notes N1–N3 (non-blocking) | R1: N1 `EncodedBatch.width` (empty memory batch = 417); N2 `held_out_evaluation` records the held-out checks, generic grid records none; N3 ablation described as inconclusive; mixed evidence re-run from unchanged packages with identical numbers |

## Accepted limits

- No strength or improvement claim; mixed and ablation numbers are
  development measurements on few deals and seeds (P10 owns the protocol).
- Held-out partners/opponents are few and correlated (P07/P08 lineage).
- Strict isolation remains Linux-only (ADR-0007).
