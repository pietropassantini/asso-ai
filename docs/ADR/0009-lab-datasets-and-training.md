# ADR-0009 — Lab: imitation datasets, supervised training and export

Status: **Accepted** (independent review PASS on the R2 implementation
`3b08198` and human sign-off 2026-12-01: "Review PASS ADR 0009 approvato";
revisions R1 and R2 are folded into the decision below and kept as history)
Date: 2026-11-30 (proposed) · 2026-12-01 (accepted)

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

The step also has to answer one environment question the repository had so
far avoided: **can PyTorch be a hard dependency of the base install?**
Torch CPU wheels are ~100–200 MB and only exist for a bounded Python range;
the course must run on a plain 4-core/8 GB laptop (§7, P13) and the
supervised path must always be available even where torch cannot be
installed.

All version identifiers below are the **final** contract of this ADR; the
values proposed during the review rounds were superseded by the revisions
recorded at the end.

## Decision

- **Layering.** A new top-level package `asso.lab` sits on engine, protocol,
  SDK and runtime; nothing below imports it (`tests/test_lab_layering.py`).
  Engine/protocol/SDK stay NumPy- and torch-free. Only
  `asso.lab.torch_train` may import torch; every other lab module is NumPy
  plus the standard library.
- **PyTorch is an optional extra, never a base dependency.**
  `pyproject.toml` gains `[project.optional-dependencies] lab` with exact
  pins for `torch==2.15.0+cpu` and its full closure (filelock 4.3.2,
  fsspec 2026.9.0, jinja2 3.1.6, MarkupSafe 3.0.4, mpmath 1.3.0,
  networkx 3.7, setuptools 84.2.1, sympy 1.14.0) plus the P05 runtime
  closure (the lab exports `.asso` through `asso.runtime`). The CPU wheels
  live on the official PyTorch index, so the documented install is
  `pip install "asso[lab]" --extra-index-url https://download.pytorch.org/whl/cpu`.
  `asso.lab.train_torch` is a lazy wrapper: without torch it raises
  `TorchUnavailable` with the documented command, and nothing else in the
  lab changes behaviour. CI installs `.[dev,lab]` on Linux so the torch code
  path is tested; `tests/test_lab_torch.py` is skipped (with a reason) where
  torch is absent. Rejected: torch in `dev` only (the tested configuration
  would differ from the documented one), and the CUDA wheel (500 MB+ of GPU
  code never used on CPU-only budgets).
- **Dataset contract `asso-imitation-0.3.0`.** A dataset is a list of
  *hands* (one deal seed each, seeds unique by construction) with, for
  every decision of every seat, the canonical encoder rows of **all legal
  actions** in canonical order plus the target index = the teacher's move.
  Samples are produced by playing the real SDK path
  (`MultiAgentAdapter` + `seat_observations`) with the frozen teacher
  factory spawned fresh per `(seat, hand)` under one `AgentLifetimeGuard`;
  each hand is re-verified with `verify_record`. Consequence, tested: a
  sample can only ever contain the acting seat's observation, so no other
  hand enters the rows (ADR-0005 non-interference).
- **Deal identity, provenance and trace binding.** Split hygiene must follow
  the *physical deal*, not a label:
  - the documented deal-seed domain is `0 <= seed < 2**64`
    (`MAX_SEED`), because the frozen RNG keeps `seed & (2**64-1)` (ADR-0006)
    — a larger seed would silently deal another seed's smazzata. Out-of-range
    configs and hands are rejected; the P04 RNG is not touched;
  - `deal_identity(state)` is the SHA-256 of the canonical 40-card partition
    (engine-sorted hands, rules §3) plus the dealer;
    `deal_identity_for(seed, hand_number)` derives it from the seed, cached;
  - every hand carries `deal_id`; a dataset rejects duplicate deal ids (a
    renamed clone is not a new deal), seeds absent from its config, hand
    numbers that are not the seed's position `+1`, and forged ids — on
    construction *and* on load;
  - **`verify_hand_trace` binds the recorded samples to the claimed deal**:
    it replays the recorded actions from the seeded deal, rebuilds each
    observation with `asso.protocol.observe`, re-encodes it with
    `asso-canonical@0.1.0` and requires byte-identical candidate ids and
    rows for every decision, in play order. It runs inside
    `DatasetHand.__post_init__` — the single construction point — so
    generation, public construction, `dataclasses.replace`, the container
    reader and both trainers refuse a hand whose rows belong to another
    deal, whatever its metadata says. Missing, extra, reordered or foreign
    decisions are rejected;
  - genuinely different deals whose *individual rows* happen to coincide are
    not policed: only the real play of the claimed deal can pass, so feature
    coincidences stay legal while a copied smazzata cannot be relabelled into
    a split;
  - accepted cost: one replay+encode pass per hand (~0.07 s/hand; 200-hand
    generation ≈ 67 s), paid once per hand object; splits reuse verified
    hands.
- **Container `asso-dataset-0.3.0`.** Deterministic ZIP (sorted names,
  1980-01-01 timestamps, 0644, deflate 9): `dataset.json` (versions, config,
  per-hand metadata including the deal id, action ids, targets, digest) plus
  six `.npy` arrays (`rows`, `offsets`, `targets`, `seats`, `moves`,
  `hands`), `allow_pickle=False`, float32/int64. The digest is SHA-256 over
  the canonical header plus the exact array bytes; versions (rules, protocol,
  encoder, baselines) are inside the digest and re-checked on load, so files
  from an earlier contract are refused by version instead of being trusted.
  The reader is strict (exact member set, no directories, no encryption,
  bounded sizes, dtype/shape checks, recomputed digest, structural
  revalidation and the trace binding for every hand), but the container is
  explicitly **not** the untrusted exchange format `.asso` is; it is a local
  lab artifact (ADR-0007 keeps its hardening where it matters).
- **Split per smazzata.** `ImitationDataset.split(val_fraction, seed)`
  shuffles the hand order with the frozen `BaselineRandom` SplitMix64 stream
  and slices, so no deal can appear on both sides; the split compares
  canonical **deal ids** (and hand keys) and `TrainResult` re-checks the
  recorded deal ids are disjoint. Datasets never repeat a deal seed (config
  validation) — without that, hand-level disjointness would be nominal.
  Trainers always split inside the training call and record both hand-key and
  deal-id lists, so every logged run is auditable.
- **Didactic NumPy network, manual backprop.** `MlpSpec` + `NumPyMlp`:
  dense layers `z = a @ W + b` in the **builder layout** `(W [in, out], b
  [out])`, activation between layers only, one linear output unit, float32.
  Initialisation is seeded PCG64 with documented He/Glorot scales and zero
  biases. The objective is the mean per-decision softmax cross-entropy
  (decision = candidate set), with `dL/dscores = (softmax - onehot)/n`;
  backpropagation is written out explicitly for teaching. Gradient
  correctness is tested against central finite differences in float32 with
  documented tolerance (`rel=5e-2, abs=2e-4`, `h=0.05`) — the day-4
  checkpoint. `layers()` returns detached copies (a snapshot never aliases
  the live parameters).
- **Trainer contracts and reproducibility boundary.** NumPy trainer
  `asso-numpy-train-0.2.0` (plain SGD, epoch shuffles from a distinct
  documented PCG64 stream `seed + 1_000_003`), PyTorch trainer
  `asso-torch-train-0.2.0` (Adam, `torch.manual_seed(seed)`). Both consume
  `TrainConfig` and return `TrainResult`, which records the split (hand keys
  and deal ids), per-epoch metrics, weights digest and an **environment
  fingerprint** (Python/platform, NumPy/torch versions from package
  metadata, BLAS thread variables, byte order). Reproducibility is claimed
  per environment and conditional on the same completed epoch count:
  `TrainResult.digest()` pins the numbers (versions, config, split, metrics,
  weights) and **excludes** wall-clock fields and the environment, which are
  audit data. Both trainers honour a soft `time_budget_s` checked between
  epochs (PRD budget logging, §7 "Tempi CPU").
- **Export is deterministic and re-validated.** `export_package` builds the
  versioned `mlp_model` graph from the trained weights (the same builder path
  as the P05 test models) and calls `write_package`, which packs, checks and
  re-loads — an emitted package is by construction accepted by the runtime.
  `torch.onnx.export` is **rejected**: it emits version-sensitive graphs
  (Shape/Scalar ops, IR/opset drift) that would need per-release
  re-validation for no didactic gain; the weight transfer is 1:1
  (transposed) and tested for losslessness and forward parity with the NumPy
  network. The archive is byte-deterministic for a given run, so timing is
  excluded from the manifest `declared` block and the model card (it lives in
  the training log).
- **Metrics, provenance and honesty.** The model card lists trainer and
  version, dataset digest, split sizes and seeds, architecture, optimiser,
  epochs and the per-epoch loss/accuracy table, and states in plain words
  that the numbers are development measurements, not certified results. The
  manifest `declared` block carries the same scalar provenance and `inspect`
  keeps printing it as DECLARED, NOT CERTIFIED (ADR-0007).
- **Contained comparison `asso-lab-compare-0.1.0`.** The public
  `development_comparison` (CLI `python -m asso.lab compare`) treats a
  supplied `.asso` file as untrusted input: it validates the package,
  computes the **effective budget** (stricter of runtime and manifest; an
  override may only tighten) and scores through `IsolatedScorer` with that
  decision/memory budget, exactly like `asso match` and the REST server.
  Isolation is **strict by default** and fails closed with
  `IsolationUnavailable` where certified containment is unavailable
  (Linux-only, ADR-0007); `strict=False` is the explicit `--diagnostic`
  opt-in and is reported as `certified: false`. The worker is owned by the
  comparison and closed in `finally` on every path; a timeout or worker
  failure surfaces as the runtime error (never a silent in-process fallback)
  and the worker is never restarted. The record carries the **execution
  facts** (backend, isolation mode, certification, effective budgets and
  their sources, worker pid) next to the numbers. The wrapped statistics are
  the frozen `asso-paired-dev-0.2.0` harness and remain descriptive: the
  official protocol (frozen budget, CIs, permutation tests, reserved seeds,
  ratings) is P10, and no strength claim appears in code, docs or reports.
  A separate, explicitly named
  `trusted_teaching_agent_factory` keeps in-process scoring for packages you
  built yourself (notebooks, unit tests); it is never the implicit path for a
  supplied file.
- **CLI.** `python -m asso.lab generate|train|compare` (JSON summaries, exit
  codes 0/1/2 consistent with `asso`), with `compare --backend onnx|numpy`,
  `--timeout-ms` (tighten only) and `--diagnostic`, so the whole supervised
  pipeline is reproducible from the shell; the console script `asso` is
  unchanged.

## Alternatives considered

- **Making torch a hard dependency.** Rejected: base install size, Python
  version range and the PRD requirement that CPU supervised training always
  works (§7). The NumPy path is complete on its own.
- **`torch.onnx.export` for the PyTorch model.** Rejected: version-sensitive
  graphs outside the single builder contract the P05 parity and cost checks
  were validated against.
- **Storing datasets as JSON/CSV.** Rejected: 257-float rows would inflate
  ~10×, lose exact float32 bytes and make digests fragile.
- **Splitting by decision instead of by hand.** Rejected: correlated
  decisions of one deal would leak into validation (CP07 "zero overlap").
- **Splitting by label or by seed value.** Rejected by the reviews: labels
  are metadata, and the RNG normalises seeds modulo `2**64`, so the split
  must compare the canonical deal identity (and, after R2, the rows must be
  proven to be that deal's play).
- **A single "score the teacher's move" binary objective.** Rejected: the
  runtime ranks candidates, so a per-decision softmax over the candidate set
  matches the deployed decision rule.
- **Running a supplied `.asso` in-process because the comparison is
  "descriptive".** Rejected by review B2: statistical status says nothing
  about executing an untrusted artifact; the worker boundary and budgets
  apply.

## Consequences

- PyTorch cost is opt-in and visible; the tested CI configuration is the
  documented one (`.[dev,lab]` on Linux, wheel from the official CPU index).
  Offline/air-gapped environments run the NumPy path only.
- `--extra-index-url` is an install-time requirement; a plain
  `pip install asso[lab]` cannot resolve `+cpu`, and the error must point at
  the documented command (`TORCH_INSTALL_HINT`, tested).
- Datasets are reproducible byte-for-byte from `(teacher, seeds)` on any
  platform (digests pinned by tests), and now *verifiable*: loading a file
  proves that every stored decision is the real play of the deal it claims.
  Any change to the teacher, the encoder, the identity or the container is a
  visible, versioned break.
- Trace verification costs one replay+encode pass per hand. Accepted: it is
  the price of a dataset where identity follows the data, and it is paid once
  per hand object.
- Training digests are environment-scoped and conditional on the completed
  epoch count; the log records the environment, and P08+ must treat weights
  as reproducible artifacts of a declared environment, not universal ones.
- The exported `.asso` is validated by the P05 loader and played by P06's
  isolated worker; strict isolation remains Linux-only, so on Windows
  `validate --strict` reports `IsolationUnavailable` (recorded, not a defect).
- Supplied models always run contained; a machine without certified
  containment can only run `--diagnostic` comparisons, which are labelled
  `certified: false` and cannot be mistaken for a certified evaluation.
- Lead time on the development laptop: 200-hand dataset ≈ 67 s (trace
  verification included), NumPy training (20 epochs, 6.4k decisions) ≈ 5 s,
  torch training (4 epochs) ≈ 10 s, a 64-hand contained comparison ≈ 6 s —
  comfortably inside a course session.

## Revision history (folded into the decision above)

The ADR was proposed on 2026-11-30 and accepted on 2026-12-01 after two
independent review rounds. Both rounds changed contracts, and the final
values above are the ones in force; this section keeps the audit trail
without re-stating superseded values as current.

| Round | Reviewed HEAD | Outcome | Change folded in |
|---|---|---|---|
| Review 2026-11-30 | `7fe3c3a` | FAIL — B1, B2; notes N1–N3 | Deal identity and provenance (64-bit seed domain, canonical deal id, duplicate/foreign/forged rejection, split by deal id); contained comparison (isolated worker, effective budgets, strict default, execution facts); environment fingerprint outside the run digest; `layers()` copies; dataset/trainer version bumps |
| Re-check 2026-12-01 | `61a1ea7` (R1) | FAIL — B2/N1/N2 closed, B1 open, N3 partial | Trace binding: `verify_hand_trace` replays and re-encodes the recorded play at `DatasetHand` construction, so samples cannot be relabelled under another deal's valid metadata; contract bump to the current dataset/container generation; evidence hashes computed over committed LF blobs with the basis stated |
| Final gate 2026-12-01 | `3b08198` (R2) | PASS + human sign-off | ADR accepted; revisions R1/R2 folded into this document |

Rejected by the reviews and never adopted: comparing labels instead of deals,
trusting declared metadata as provenance, and executing supplied models
in-process.

## Accepted limits

- Strict isolation is Linux-only (ADR-0007); diagnostic runs are never
  certified.
- Reproducibility is per environment and per completed epoch count.
- The dataset container is a local teaching artifact, not an exchange format;
  `.asso` remains the only hardened untrusted-artifact boundary.
- Deal identity and trace binding cover the *whole* hand: a dataset cannot
  carry a subset of a deal's decisions, nor decisions from another deal.
- No playing-strength claim is made anywhere; the official statistical
  protocol is P10.
