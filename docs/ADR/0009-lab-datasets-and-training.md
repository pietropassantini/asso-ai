# ADR-0009 — Lab: imitation datasets, supervised training and export

Status: Proposed (needs independent review PASS and human sign-off)
Date: 2026-11-30

## Context

P07 (PRD §4) must generate datasets from the baselines, split them per
smazzata, provide a didactic NumPy network and a PyTorch model that can be
exported, and measure CP07: zero overlap between splits, loss and metrics
recorded, the exported model playing legally, and a comparison against
Random and Classic.

The PRD fixes the constraints: the Lab uses NumPy/PyTorch on CPU,
imitation learning, splits per deal, and a log of seed, hash, configuration,
versions and budget (§2); the runtime's canonical input is
`observation + candidate move` with N finite scores (§2); `.asso` is the
only tournament artifact (ADR-0007); baselines and their digests are frozen
(ADR-0006); datasets must not leak hidden information (ADR-0005); and no
result may be claimed without evidence (§3, §5).

The step also has to answer one environment question the repository has so
far avoided: **can PyTorch be a hard dependency of the base install?**
Torch CPU wheels are ~100–200 MB and only exist for a bounded Python
range; the course must run on a plain 4-core/8 GB laptop (§7, P13) and the
supervised path must always be available even where torch cannot be
installed.

## Decision

- **Layering.** A new top-level package `asso.lab` sits on engine,
  protocol, SDK and runtime; nothing below imports it
  (`tests/test_lab_layering.py`). Engine/protocol/SDK stay NumPy- and
  torch-free. Only `asso.lab.torch_train` may import torch; every other lab
  module is NumPy + stdlib.
- **PyTorch is an optional extra, never a base dependency.**
  `pyproject.toml` gains `[project.optional-dependencies] lab` with exact
  pins for `torch==2.15.0+cpu` and its full closure (filelock 4.3.2,
  fsspec 2026.9.0, jinja2 3.1.6, MarkupSafe 3.0.4, mpmath 1.3.0,
  networkx 3.7, setuptools 84.2.1, sympy 1.14.0) plus the P05 runtime
  closure (the lab exports `.asso` through `asso.runtime`). The CPU wheels
  live on the official PyTorch index, so the documented install is
  `pip install "asso[lab]" --extra-index-url https://download.pytorch.org/whl/cpu`.
  `asso.lab.train_torch` is a lazy wrapper: without torch it raises
  `TorchUnavailable` with the documented command, and **nothing else in the
  lab changes behaviour**. CI installs `.[dev,lab]` on Linux so the torch
  code path is tested; `tests/test_lab_torch.py` is skipped (with a
  reason) where torch is absent. Rejected: torch in `dev` only (would make
  the tested configuration differ from the documented one), and a
  `torchvision`-style pin of the CUDA wheel (500 MB+ of GPU code never used
  on CPU-only budgets).
- **Dataset contract `asso-imitation-0.1.0`.** A dataset is a list of
  *hands* (one deal seed each, seeds unique by construction) with, for
  every decision of every seat, the canonical encoder rows of **all legal
  actions** in canonical order plus the target index = the teacher's move.
  Samples are produced by playing the real SDK path
  (`MultiAgentAdapter` + `seat_observations`) with the frozen teacher
  factory spawned fresh per `(seat, hand)` under one `AgentLifetimeGuard`;
  each hand is re-verified with `verify_record`. Consequence, tested: a
  sample can only ever contain the acting seat's observation, so no other
  hand enters the rows (ADR-0005 non-interference).
- **Container `asso-dataset-0.1.0`.** Deterministic ZIP (sorted names,
  1980-01-01 timestamps, 0644, deflate 9): `dataset.json` (versions,
  config, per-hand metadata, action ids, targets, digest) plus six `.npy`
  arrays (`rows`, `offsets`, `targets`, `seats`, `moves`, `hands`),
  `allow_pickle=False`, float32/int64. The digest is SHA-256 over the
  canonical header plus the exact array bytes; versions (rules, protocol,
  encoder, baselines) are inside the digest and re-checked on load. The
  reader is strict (exact member set, no directories, no encryption,
  bounded sizes, dtype/shape checks, recomputed digest, structural
  revalidation of every sample) but the container is explicitly **not**
  the untrusted exchange format `.asso` is; it is a local lab artifact
  (ADR-0007 keeps its hardening where it matters).
- **Split per smazzata.** `ImitationDataset.split(val_fraction, seed)`
  shuffles the hand order with the frozen `BaselineRandom` SplitMix64
  stream and slices, so no decision of a deal can appear on both sides
  (tested on decisions, not just on hand keys). Datasets never repeat a
  deal seed (config validation) — without that, hand-level disjointness
  would be nominal. Trainers always split inside the training call and
  record both hand-key lists, so every logged run is auditable.
- **Didactic NumPy network, manual backprop.** `MlpSpec` + `NumPyMlp`:
  dense layers `z = a @ W + b` with the **builder layout** `(W [in, out], b
  [out])`, activation between layers only, one linear output unit, float32.
  Initialisation is seeded PCG64 with documented He/Glorot scales and zero
  biases. The objective is the mean per-decision softmax cross-entropy
  (decision = candidate set), with `dL/dscores = (softmax - onehot)/n`;
  backpropagation is written out explicitly for teaching. Gradient
  correctness is tested against central finite differences in float32 with
  documented tolerance (`rel=5e-2, abs=2e-4`, `h=0.05`) — the
  day-4 checkpoint.
- **Trainer contracts and reproducibility boundary.** NumPy trainer
  `asso-numpy-train-0.1.0` (plain SGD, epoch shuffles from a distinct
  documented PCG64 stream `seed + 1_000_003`), PyTorch trainer
  `asso-torch-train-0.1.0` (Adam, `torch.manual_seed(seed)`). Both consume
  `TrainConfig` and return `TrainResult`. **Reproducibility is claimed
  per environment**: same `(dataset digest, config)` on the same
  NumPy/BLAS (or torch CPU build) reproduces the same weights; no
  cross-build bit-equality is claimed. `TrainResult.digest()` pins the
  reproducible content (versions, config, split, per-epoch metrics, weights
  SHA-256) and **excludes** wall-clock fields (`elapsed_s`,
  `stopped_early`); timing lives in the log. Both trainers honour a soft
  `time_budget_s` checked between epochs (PRD budget logging, §7 "Tempi
  CPU").
- **Export is deterministic and re-validated.** `export_package` builds the
  versioned `mlp_model` graph from the trained weights (same builder path as
  the P05 test models) and calls `write_package`, which packs, checks and
  re-loads — an emitted package is by construction accepted by the runtime.
  `torch.onnx.export` is **rejected**: it emits version-sensitive graphs
  (Shape/Scalar ops, IR/opset drift) that would need per-release
  re-validation for no didactic gain; the weight transfer is 1:1
  (transposed) and tested for losslessness and forward parity with the
  NumPy network. The archive is byte-deterministic for a given run, so
  `elapsed_s`/`stopped_early` are excluded from the manifest `declared`
  block and the model card (they are in the training log).
- **Metrics, provenance and honesty.** The model card lists trainer and
  version, dataset digest, split sizes and seeds, architecture, optimiser,
  epochs and the per-epoch loss/accuracy table, and states in plain words
  that the numbers are development measurements and not certified results.
  The manifest `declared` block carries the same scalar provenance and
  `inspect` keeps printing it as DECLARED, NOT CERTIFIED (ADR-0007).
- **Comparison.** `development_comparison(...)` wraps the frozen
  `asso-paired-dev-0.2.0` harness against Random/Greedy/Classic. Numbers
  are descriptive only; the official protocol (frozen budget, CIs,
  permutation tests, reserved seeds, ratings) stays P10. No strength claim
  appears in code, docs or reports.
- **CLI.** `python -m asso.lab generate|train|compare` (JSON summaries,
  exit codes 0/1/2 consistent with `asso`) so the whole supervised
  pipeline is reproducible from the shell without extra tooling; the
  console script `asso` is unchanged.

## Alternatives considered

- **Making torch a hard dependency.** Rejected: base install size, Python
  version range and the PRD requirement that CPU supervised training always
  works (§7). The NumPy path is complete on its own.
- **`torch.onnx.export` for the PyTorch model.** Rejected for the reasons
  above; the graph would also escape the single builder contract the P05
  parity and cost checks were validated against.
- **Storing datasets as JSON/CSV.** Rejected: 257-float rows would inflate
  ~10×, lose exact float32 bytes and make digests fragile.
- **Splitting by decision instead of by hand.** Rejected: correlated
  decisions of one deal would leak into validation (CP07 "zero overlap").
- **Holding the split inside the dataset file.** Rejected: the split is a
  training decision; keeping it in `TrainConfig` keeps datasets reusable and
  the run log self-describing.
- **A single "score the teacher's move" binary objective.** Rejected: the
  runtime ranks candidates, so a per-decision softmax over the candidate set
  is the objective that matches the deployed decision rule.
- **Piccolo: skipping gradient tests.** Rejected by CP07/academy day 4.

## Consequences

- PyTorch cost is opt-in and visible; the tested CI configuration is the
  documented one (`.[dev,lab]` on Linux, wheel from the official CPU
  index). Offline/air-gapped environments can run the NumPy path only.
- `--extra-index-url` is an install-time requirement; a plain
  `pip install asso[lab]` fails to resolve `+cpu` and the error must point
  at the documented command (`TORCH_INSTALL_HINT`, tested).
- Datasets are reproducible byte-for-byte from `(teacher, seeds)` on any
  platform; digests are pinned by tests, so any change to the teacher, the
  encoder or the container is a visible, versioned break.
- Training digests are environment-scoped; the report records the observed
  digests and the exact configuration, and P08+ must treat the weights as
  reproducible artifacts of a declared environment, not universal ones.
- The exported `.asso` is validated by the P05 loader and by P06's isolated
  worker; strict isolation remains Linux-only, so on Windows
  `validate --strict` still reports `IsolationUnavailable` (not a P07
  defect; recorded in the report).
- Lead time: 200-hand dataset ≈ 25 s, NumPy training (20 epochs, 6.4k
  decisions) ≈ 5 s, torch training (4 epochs) ≈ 13 s on the development
  laptop — comfortably inside a course session.

## Revision R1 — independent review FAIL (B1, B2); N1–N3 notes

Status of this revision: Proposed (re-check pending). The independent review
of 2026-11-30 (`docs/review/P07-lab-supervised.md`) accepted the numerical
work but found two blocking contract defects and three notes. This revision
tightens the contracts; the earlier version tags are superseded.

### B1 — deal identity, not labels

*Finding.* `DatasetConfig` rejected equal seed integers but the frozen RNG
normalises its state modulo `2**64`, so seeds `s` and `s + 2**64` deal the
same smazzata; and a hand could be cloned with new labels while the
constructor only compared labels. A whole duplicated deal could therefore
sit on both sides of a "disjoint" split.

*Decision.*

- **Seed domain.** The documented deal-seed domain is `0 <= seed < 2**64`
  (`MAX_SEED`); a config or hand outside it is rejected with an explicit
  message instead of dealing an alias. The frozen P04 RNG is *not* touched.
- **Canonical deal identity.** `deal_identity(state)` hashes the canonical
  40-card partition plus the dealer (the engine's sorted hands, rules §3);
  `deal_identity_for(seed, hand_number)` derives it from the seed. Labels,
  scores and hand numbers are not part of the identity.
- **Provenance validation.** Every `DatasetHand` carries `deal_id`. An
  `ImitationDataset` rejects duplicate deal ids (a renamed clone is not a
  new deal), requires each hand's seed to be in the generation config, its
  hand number to be that seed's position `+ 1`, and its declared deal id to
  equal the one its seed really deals. The same validation runs on load, so
  a tampered container cannot smuggle a duplicate.
- **Split hygiene on deals.** `DatasetSplit` checks the canonical deal ids
  (not only the keys) and `TrainResult` re-checks them, so a trainer cannot
  log a nominally disjoint split over a repeated smazzata.
- **Versions.** Dataset contract `asso-imitation-0.2.0`, container
  `asso-dataset-0.2.0`; dataset digests change accordingly.
- **Accepted cost/limit.** Identity is re-derived per hand at construction
  and load (cached per `(seed, hand_number)`), which costs one deal per hand:
  200 hands ≈ +25 s generation. Genuine coincidental feature-row equality
  between *different* deals stays legal and is not policed.

### B2 — supplied `.asso` files run contained

*Finding.* `python -m asso.lab compare --model PATH` scored an arbitrary
package in the caller process, without the P05/P06 worker boundary or the
effective budgets. "Descriptive statistics" says nothing about *how* an
untrusted artifact executes.

*Decision.*

- The public comparison (`asso-lab-compare-0.1.0`) loads and validates the
  package, computes the **effective budget** (stricter of runtime and
  manifest; an override may only tighten), and scores through
  `IsolatedScorer` with that decision/memory budget.
- **Strict is the default**; where certified containment is unavailable it
  raises `IsolationUnavailable` (Linux-only, ADR-0007). `strict=False` is the
  explicit `--diagnostic` opt-in and is reported as `certified: false`.
- The worker is **owned** by the comparison and closed in `finally` on every
  path; a timeout/worker failure surfaces as the runtime error (the SDK's
  `AgentError` wrapper is unwrapped) and the worker is never restarted.
- The record carries **execution facts**: backend, isolation mode,
  certification, effective decision/memory budgets with their sources, worker
  pid. The numbers and the way they were produced travel together.
- The in-process helper is renamed `trusted_teaching_agent_factory` and
  documented as trusted-only (notebooks, unit tests, our own packages); it is
  never the implicit path for a supplied file. `asso match` and the REST
  server keep their existing isolated paths.

### N1 — environment and time-budget reproducibility

Every run log now carries an `environment` fingerprint (Python and platform,
NumPy/torch versions from package metadata, BLAS thread variables,
byte order). It is recorded but **excluded from the run digest** (which stays
a digest of the numbers produced). Reproducibility is documented as
conditional on the same completed epoch count: a run stopped by the soft
wall-clock budget is reproducible only at the same stop point.

### N2 — `NumPyMlp.layers()` returns copies

`layers()` now returns detached copies, so a snapshot cannot mutate the live
network or observe later updates; regression test asserts no shared memory.

### N3 — evidence hygiene

The report's hash table, per-file test counts and CI references are
regenerated from the reworked tree; the step document hash in the previous
report was stale because the document had changed with the CI note.

### Consequence of R1

Trainer version tags move to `asso-numpy-train-0.2.0` and
`asso-torch-train-0.2.0` (records carry deal ids and the environment
fingerprint). The dataset contract and container are incompatible with
`0.1.0` and reject old files by version, as intended.

## Revision R2 — re-check FAIL: samples must be bound to the deal (B1)

Status of this revision: Proposed (independent re-check pending). The re-check
of 2026-12-01 (`docs/review/P07-lab-supervised.md`, reviewed HEAD `61a1ea7`,
rework `b86f249`) closed B2 and notes N1/N2, but kept **B1** open: the deal id
was re-derived from the *claimed* seed/hand number and never checked against
the **recorded samples**, so a hand could keep valid metadata and carry
another deal's rows. The reviewer's reproduction kept hand 5's correct
`seed=4`/`hand_number=5`/`deal_id`/`hand_key` and replaced only its samples
with copies of hand 1's; construction, digest, save, load, split and one
training epoch all accepted it, putting 40 identical decisions on both sides.

### Decision: the trace is part of the dataset contract

- **`verify_hand_trace(hand)`** replays the teacher's recorded actions from
  the seeded deal (`deal_hand(BaselineRandom(seed), hand_number)`), rebuilds
  every observation with `asso.protocol.observe`, re-encodes it with the
  official encoder (`asso-canonical@0.1.0`) and requires **byte-identical
  candidate ids and rows** at every decision, in the order the hand was
  played (each acting seat consumes its own decisions chronologically).
  Missing, extra, reordered or foreign decisions raise `DatasetError`.
- The check runs in **`DatasetHand.__post_init__`**, which is the single
  construction point for every hand: generation, public construction,
  `dataclasses.replace`, the container reader and the trainers (splits reuse
  the already-verified hand objects). A hand whose data does not belong to
  its declared deal therefore cannot exist in memory, on disk or in a
  training run — the requirement is enforced by construction, not by a check
  someone may forget to call.
- **Identity stays data-driven.** Only the rows of the claimed deal's real
  play can pass, so a duplicated smazzata cannot be relabelled into a split
  even with impeccable metadata. Genuinely different deals whose *individual
  rows* happen to coincide are unaffected (no rule polices row equality).
- **Versions.** The acceptance contract changed, so the dataset contract is
  `asso-imitation-0.3.0` and the container `asso-dataset-0.3.0`; `0.2.0`
  files are refused by the version check (they cannot prove the binding).
  Trainers stay at `0.2.0`: their own record format is unchanged and they pin
  the dataset digest.
- **Cost and limits.** One extra replay+encode pass per hand: 200-hand
  generation went from 52.5 s to 66.9 s and load/verify costs the same order
  per hand (~0.07 s). Accepted for a didactic artifact; cached deal states
  keep repeated validation cheap, and a hand object is verified once.
- **Regressions.** Construction, load and trainer paths are covered by
  `tests/test_lab_dataset.py` (copied whole hand, single swapped decision,
  missing/extra decisions, container round-trip, genuine hand accepted,
  trainer split) and by the reviewer probe reproduction in
  `experiments/p07/reviewer_probes.py`, which now asserts the rejection.

### Re-check items closed in R2

- **B1** — recorded samples bound to their deal identity (this section).
- **N3** — evidence hygiene: the artefact hashes in the report are now
  computed over the **committed blobs, LF-normalised**, and the basis is
  stated explicitly in the report; the stale step-document hash and the
  stale "pending push" note are replaced with the published state and the
  CI run that covered it.
