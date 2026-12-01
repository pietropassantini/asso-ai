# Independent review — P09 (Self-play and cooperation)

| Field | Value |
|---|---|
| Reviewer | Codex, independent reviewer; authored none of the implementation |
| Step / checkpoint | P09 / CP09 |
| Branch | `p09-selfplay` |
| Reviewed HEAD | `b3c36b9d2be8257540fa1ea94115b5b443e7eb7c` |
| Implementation | `5a41c18`; evidence `b3c36b9` |
| Base main | `8cf4a67f2f347af1b3e75fd66d3acb6bce04c0d8` (P08 approved, ADR-0010 Accepted) |
| Date | 2026-12-01 |

## Verdict

- [x] **PASS — no blocking findings in the reviewed P09 reference path**
- [ ] FAIL

CP09 is satisfied: partner/opponent pools, immutable checkpoints, a public-memory
encoder usable by the runtime, exported ASSO Zero models, state-separation tests,
a three-seed history ablation, and comparison with four held-out partners and
four held-out opponents. This is a pipeline/contract review, not a playing-strength
certification. Three non-blocking notes appear below.

No implementation fix, ADR acceptance, approval-status change or merge was performed.
ADR-0011 remains **Proposed**: the added official encoder and additive runtime
contract amendments need human sign-off under AGENTS.md / PRD §3.

## Scope and independent checks

Read AGENTS.md, PRD P09/CP09 and adjacent P10 boundary, ADR-0011, relevant existing
encoder/runtime/P08 contracts, step/report/reference script, implementation and
tests. The diff comprises 46 paths, including six model packages and their large
logs; no dependency was added. Changes to SDK/runtime are necessary to make the
public-memory model exportable rather than a lab-only feature. No official
statistical protocol or rating was introduced.

The review used Linux, CPython 3.12.14 and the exact pinned dev/lab dependencies,
including optional torch 2.15.0+cpu for inherited tests. Test/reference processes
used `OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1`.

| Check | Independently observed result |
|---|---|
| `.venv/bin/python -m pytest` | **933 passed, 4 skipped in 181.81 s** |
| `.venv/bin/python -m ruff check .` | All checks passed |
| `.venv/bin/python -m ruff format --check .` | 120 files already formatted |
| `.venv/bin/python -m mypy` | No issues in 116 source files |
| `.venv/bin/python -m pip check` | No broken requirements |
| `git diff --check origin/main...HEAD` | Clean |
| Bounded credential-pattern scan | 211 tracked files, no matches |

The four skips are inherited rejection tests for non-Linux strict-containment
behavior. Linux strict paths executed. One pre-existing SyntaxWarning concerns
an unescaped regex in `tests/test_sdk_baselines.py`; it does not affect the result.

Exact-HEAD CI [run 46652677651](https://github.com/pietropassantini/asso-ai/actions/runs/46652677651)
succeeded: Quality Python 3.12 and 3.14, Secret scan, Dependency inventory; all
inspected job steps succeeded. This supersedes the report's statement that CI had
not yet run. The local scan is a bounded pattern check, not a claim of exhaustive
secret detection; CI's gitleaks job is separate evidence.

## Memory, runtime and state separation

- The memory encoder appends 160 played-by features to the unchanged 257 canonical
  features. They derive from the provided public history and relative seats;
  they encode card authorship, not the chronological sequence. No hidden engine
  hand is passed to the encoder. The 960 hidden-redistribution comparisons pass.
- Encoder id/spec digest and model input width are checked together. Unknown ids,
  foreign digests and manifest/pipeline mismatches are rejected. The registry is
  immutable and allows only runtime-shipped encoders, without package code.
- Independently loaded the previous `main` archive writer and the P09 writer on
  identical canonical ONNX bytes/metadata: their complete output archives are
  **byte-identical**, SHA-256
  `c0f64808aa81d16b4a8333b0e56cf457798d9cd339ff0242baa2c319ee8fe7d8`.
  Existing canonical package tests also pass.
- Fresh agents are created per seat/hand under the lifetime guard. Only learner
  seats record transitions; read-only latest/checkpoint weights are copied from
  the online model. Updates happen after the hand. The submitted replay tests
  rebuild chosen/next candidate rows and team rewards from verified public logs.
- Independently audited all 3,600 committed episode records: memory/canonical
  arms have identical pool draws, learner seats, deal seeds, role schedule and
  epsilon for each training seed. Checkpoint draws stay within the newest five
  previously completed checkpoints, none is drawn before creation, each learner
  seat contributes ten transitions, Classic never enters a training draw, and
  the learner leads exactly 300 of 600 hands in every run.

## Artifact integrity and complete reference reproduction

Independently recomputed all six self-play numerical digests, decoded the ONNX
initializers to recompute the weight digests, checked package SHA-256 against
reference JSON, and checked mixed-log digests and per-pair arithmetic/counts.
All match. Each mixed run has 16 ordered partner/opponent pairs, 48 learner hands
and 24 clone-reference hands per pair: **768 learner + 384 reference hands**.

The reference script was copied outside the checkout so submitted artifacts were
not overwritten. Its held-out P07 package was regenerated from the original
200 Classic-teacher deals and training config; the asserted P07 weight digest
is `d41686a8bdb30fd597b210700c3736b0466ccedbc112061d63b6ed44569abfaf`.
P08 seed-1/2 packages were copied unchanged. These are repository-built trusted
models, not arbitrary supplied packages executed in-process.

Commands repeated from the checkout with `PYTHONPATH=src`, using that scratch copy:

```bash
python ../p09-reference/p09/reference_run.py arm --encoder memory
python ../p09-reference/p09/reference_run.py arm --encoder canonical
python ../p09-reference/p09/reference_run.py summary
```

Both arms completed all three default 600-episode runs (exit 0), followed by
the memory seed-0 repeat. All six numerical run/weight digests match the
submission, and the repeat again matches. Every unpacked package member is
**byte-identical** to its submitted counterpart; whole ZIP byte identity across
platforms is not assumed. All six mixed logs are identical as JSON values.

All six models passed runtime validation including **strict Linux** mode and
conformance (4 hands / 160 decisions per model). Every contained Classic
comparison ran with `certified: true` and reproduced its win/draw/loss counts
and point differences. Here certified describes the execution containment,
not playing strength or an official P10 benchmark.

| Arm / seed | Training seconds | Final curve vs Greedy | Mixed learner mean | Contained vs Classic |
|---|---:|---:|---:|---:|
| memory / 0 | 38.37 | -0.734375 | +0.019531 | -0.593750 |
| memory / 1 | 44.22 | +0.187500 | -1.062500 | -1.359375 |
| memory / 2 | 40.31 | -1.453125 | -0.441406 | -2.093750 |
| canonical / 0 | 36.18 | -1.265625 | -0.792969 | -2.250000 |
| canonical / 1 | 38.81 | +0.062500 | -0.382812 | -1.265625 |
| canonical / 2 | 36.29 | -0.375000 | -0.611979 | -1.531250 |

The two arms ran in parallel; timings are host-specific descriptive measurements.
Mixed evaluation took 45.03–48.64 seconds per learner; the seed-0 memory repeat
took 42.74 seconds and reproduced run digest
`19112cadaba1d50531e85605f7e10508e096dc7b60a0a7f3204481316ac0e912`.

The final summary (exit 0) exactly reproduces the submitted ablation, per-partner
cooperation and paired differences. Memory minus canonical mixed learner mean
is +0.101128 (sample std 0.748514 across three training seeds; descriptive only).
The summary also re-trained the default P08 seed 0: digest
`e0a634ea71f36e64728b01f8512c133e8a4611cba59f285c2e286abaa8fa7882`,
identical to the current committed P08 reference after its approved R1 fixes.
Thus encoder parameterization preserves the accepted P08 training path.

A premature reviewer invocation of `summary` before the memory arm wrote its
final report failed with a missing-file error; it was rerun successfully after
both arms completed. This was invocation ordering, not a product failure.

## Non-blocking findings

### N1 — Empty memory batches expose the canonical dimension

Location: `src/asso/sdk/encoder.py`, `EncodedBatch.dim`;
`src/asso/sdk/memory_encoder.py`, `encode_memory_batch`.

Reproduced on a valid observation with `encode_memory_batch(observation, [])`:
`encoder == "asso-memory@0.1.0"`, but `dim == 257`, whereas its spec declares 417.
The fallback dimension is still hard-coded to the canonical encoder. This also
affects observations without legal candidates. Preserve the producing encoder's
width for empty batches and cover canonical/memory empty cases. Non-blocking for
the reference/runtime action path: real decisions have candidates and the runtime
rejects empty legal-action batches before scoring.

### N2 — The generic mixed API overstates held-out validation in its metadata

Location: `src/asso/lab/mixed_eval.py`, `mixed_evaluation`, `check_held_out`,
`MixedEvaluation.to_dict`; corresponding README/module wording.

`mixed_evaluation` intentionally supports arbitrary grids and does not receive
training provenance. `check_held_out` is a separate name-based guard; the deal
overlap predicate is optional. Reproduced a successful one-partner/one-opponent
call using the training member Greedy and training deal 20000, omitting those
guards: the output still unconditionally says "with held-out partners/opponents".
The helper rejects that grid when explicitly called.

Document the generic API's caller obligations and avoid an unconditional held-out
claim, or expose a CP09 wrapper receiving training configuration/provenance and
recording the checks. Names alone cannot authenticate aliased factories/packages.
**The submitted reference is correct:** it explicitly checks four distinct named
held-out agents and supplies the disjoint-deal predicate; their actual factories
and package provenance were inspected. No reference-result leakage was found.

### N3 — Keep the ablation conclusion descriptive

Location: `reports/P09-selfplay.md`, History ablation / Limits.

Prefer "no consistent descriptive advantage in these runs; evidence is
inconclusive" to "no detectable effect" / "shows no effect". No inferential test
or power analysis was run, as the report itself correctly discloses. This does
not establish absence of an effect or practical equivalence. The wider first
layer also changes parameter count and seeded initialization, so the comparison
is a useful end-to-end feature ablation, not an isolated causal estimate for
public information alone. No extra statistical protocol is requested in P09;
that remains P10 scope.

## Limits and next gate

The four held-out policies are few and correlated through P07/P08 lineage. The
mixed and ablation figures use 12 deals and three training seeds and remain
public development measurements, not a reserved tournament holdout or a strength
claim. Cooperation should be read per partner: for this symmetric grid, clone
references cancel in the grand mean, so grand-mean cooperation delta equals
mean learner difference algebraically. The implementation and report disclose
this and the relevant regression test passes.

P09 may proceed to human review of **ADR-0011**. This independent PASS does not
accept that ADR or authorize a release/merge by itself.
