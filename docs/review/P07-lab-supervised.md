# Independent review — P07 (Dataset e training supervisionato)

**Latest re-check (2026-12-01, HEAD `a97f302`, rework `3b08198`): PASS.**
B1/B2 and N1–N3 are resolved within the reviewed P07 scope. Recorded samples
are now replayed and re-encoded against their claimed deal at construction
and load; the copied-hand reproduction is rejected even with a valid file
digest. Full suite: **798 passed, 4 expected platform skips**; exact-HEAD CI
green. Earlier FAIL verdicts/probes below are historical.

**Human gate (2026-12-01): sign-off given — ADR-0009 Accepted, P07 APPROVED
and merged into `main` as `4d6a6c4`.** See "Human gate" at the end; the
reviewer's text below is kept verbatim.

| Field | Value |
|---|---|
| Reviewer | Codex, independent reviewer; authored none of the implementation |
| Step / checkpoint | P07 / CP07 |
| Branch | `p07-lab-supervised` |
| Reviewed HEAD | `7fe3c3aceb45ef17f4e7f51ada7959dcead53dcd` |
| Implementation | `6924d8d66a3f57ecbc49dcd370e61f7e37b2cf40` |
| Base main | `dc67e1e` (P06 approved and merged) |
| Date | 2026-11-30 |

## Original verdict (see latest re-check below)

- [ ] PASS
- [x] **FAIL — B1/B2 require rework and independent re-check**
- [ ] WAITING_INDEPENDENT_REVIEW (re-check)

The full suite, mathematical gradient/export checks and the reference run
execute successfully. Two blocking findings remain: the split checks keys
instead of effective deal identity, allowing entire duplicated hands across
training/validation; and the public comparison command executes supplied
`.asso` graphs in the caller without the P05 worker boundary or budgets.

No implementation change, ADR acceptance, P07 approval or merge was made.
P07 remains WAITING_INDEPENDENT_REVIEW; ADR-0009 remains Proposed.

## Independently repeated evidence

- [x] Read AGENTS.md, PRD P07 and inherited lab/runtime requirements,
  accepted baseline/runtime contracts, proposed ADR-0009, P07 step/report,
  reference script/artifact, all new lab modules and associated tests.
- [x] Scope: 26 changed paths confined to lab, tests, experiment, docs,
  optional-dependency pins, CI install lines, README and ignore rules.
  No engine/protocol/SDK/runtime implementation change in this step.
- [x] Installed `.[dev,lab]` with the documented official CPU wheel index in
  the existing Python 3.12.14 Linux venv. Exact new pins resolved, including
  `torch==2.15.0+cpu` and its declared closure. `pip check` is clean.
- [x] Full verification with **OMP_NUM_THREADS=1, MKL_NUM_THREADS=1 and
  OPENBLAS_NUM_THREADS=1** for tests/reference/math probes. These are
  reviewer environment settings; no project configuration was changed.

  | Command / check | Result |
  |---|---|
  | `.venv/bin/python -m pytest` | **776 passed, 3 skipped in 121.38s** |
  | `.venv/bin/python -m ruff check .` | All checks passed! |
  | `.venv/bin/python -m ruff format --check .` | 104 files already formatted |
  | `.venv/bin/python -m mypy` | Success: no issues found in 103 source files |
  | `.venv/bin/python -m pip check` | No broken requirements found |
  | `git diff --check origin/main...HEAD` | Clean |
  | Report hash table | **18/19 match**; all 17 Python source/test/experiment prefixes match; stale step-document hash is N3 |
  | Independent credential-pattern scan | **155 tracked files, no matches** |

  The three Linux skips are inherited non-Linux strict-rejection cases;
  the PyTorch module and strict Linux runtime tests execute. Lab collection
  is **55 tests**: dataset 16, NumPy 19, torch 8, CLI 5, compare 3,
  layering 4. The total agrees with the report; some per-file counts do not
  (N3).
- [x] Exact-HEAD CI verified via GitHub API:
  [run 46495174624](https://github.com/pietropassantini/asso-ai/actions/runs/46495174624),
  SHA `7fe3c3aceb45ef17f4e7f51ada7959dcead53dcd`, success. Quality Python
  3.12/3.14, Secret scan and Dependency inventory all succeeded; every
  inspected step succeeded. This is newer than the two evidence runs
  recorded in the report. The local bounded scan checked private-key
  headers, GitHub/AWS/OpenAI/Slack credential patterns and credential-bearing
  HTTP URLs; it is not a local gitleaks execution.

## Independent mathematical and end-to-end checks

Manual NumPy backprop was compared against PyTorch autograd on the same
weights, candidate rows, segment boundaries and targets, across **all four
activations**. The resulting builder graph was also scored through ONNX
Runtime. No model or runtime code was modified.

| Activation | Loss absolute difference | Maximum weight-gradient absolute difference | ONNX score maximum absolute difference |
|---|---:|---:|---:|
| ReLU | 4.81e-08 | 2.38e-07 | 7.15e-07 |
| Tanh | 1.67e-07 | 2.38e-07 | 2.98e-07 |
| Sigmoid | 1.20e-08 | 1.86e-08 | 6.71e-08 |
| Leaky ReLU | 8.78e-08 | 2.38e-07 | 7.15e-07 |

Gradient assertions used `atol=2e-6, rtol=2e-4`; ONNX parity used the
accepted `1e-5 + 1e-4*abs(reference)` tolerance. Bias gradients also passed.
The submitted numerical finite-difference and deterministic training tests
pass independently in the full suite.

The complete default `experiments/p07/reference_run.py` was copied outside
the checkout and executed with the dev venv and `PYTHONPATH=src`, so its
artifacts did not overwrite the submitted evidence JSON. It completed with:

| Evidence | Independent result |
|---|---|
| Dataset | 200 hands, 8,000 decisions, 44,003 candidate rows |
| Dataset digest | `84a6731e7e286f289a74929d6084741e337789f3fb8c5d4b3759efce263d0929`, **identical to submitted evidence** |
| Standard reference split | 160/40 hands, no shared hand keys; B1 concerns other accepted inputs |
| NumPy training | 20 epochs; train loss 1.144400 → 0.026422; validation loss 0.786854 → 0.117558; validation accuracy 0.963750 |
| NumPy runtime validation | Valid; strict run certified on Linux; 40 legal moves; NumPy/ORT max abs difference 1.525879e-05, within combined tolerance |
| NumPy conformance | PASS, 6 hands / 240 decisions |
| Random development comparison | 63 wins / 0 draws / 1 loss, mean difference +6.703125 on 64 hands |
| Classic development comparison | 27 wins / 7 draws / 30 losses, mean difference -0.046875 on 64 hands |
| Torch training | 4 epochs; train loss 1.111841 → 0.197073; validation loss 0.566629 → 0.165480; accuracy 0.958750 |
| Torch repeat | Identical within this environment; run digest `f3daf5d6393c60d89ac59b90035c057615fff728861952b0d5a84dbac768ac61` |
| Torch export/conformance | Valid; max abs NumPy/ORT difference 5.722046e-06; 40 isolated legal moves; conformance PASS on 4 hands / 160 decisions |

NumPy reference metrics and development outcomes reproduce the submission.
Torch's later-epoch results differ slightly from the Windows artifact;
this is consistent with the explicitly environment-scoped reproducibility
contract. Both repetitions on this Linux build agree. No strength claim or
P10 statistical conclusion follows from these development measurements.

## CP07 assessment

| Requirement | Assessment |
|---|---|
| Baseline imitation dataset, acting-seat observations | Implemented through SDK observations/canonical encoder; normal provenance tests pass. |
| Zero overlap between splits by deal | **FAIL — B1**, although ordinary reference seeds and existing key-disjointness tests pass. |
| NumPy didactic network/manual gradients | Implemented; independently checked against autograd and ONNX across all activations. |
| PyTorch train/export | Exact CPU extra installs; trainer, deterministic repeat, transfer and export tests pass. |
| Loss/metrics/provenance recorded | Implemented; environment/soft-budget caveat in N1. |
| Exported model plays legally | Independent reference validation/conformance pass. |
| Comparison against Random/Classic | Numerical development results reproduce; **B2** blocks the public file-input execution path. |
| Dependencies/governance | Scope contained; ADR-0009 optional-extra and new contracts still require human approval after technical PASS. |

## Blocking findings

### B1 — P1: distinct keys/seeds do not guarantee distinct deals; entire hands leak across splits

Locations: `src/asso/lab/dataset.py:202` / `:242` / `:316` / `:358`;
underlying fixed RNG normalization `src/asso/sdk/baselines.py:139`.

`DatasetConfig` rejects equal Python seed integers, but allows any
non-negative integer. The frozen `BaselineRandom` initializes its state as
`seed & MASK` (64 bits), so seeds separated by `2**64` are equivalent.
Generation labels a hand with `f"{seed}:{hand_number}"`; split validation
compares only these strings. Different labels can therefore describe the
same physical deal and even the same complete encoded teacher trajectory.

**Independent normal-generation reproduction:**

```
DatasetConfig(seeds=(0, 1, 2, 3, 2**64), teacher="classic")
hand keys: "0:1" and "18446744073709551616:5"
all 40 samples: identical rows, candidate ids and teacher targets
split(val_fraction=0.4, seed=1):
  train keys = ("2:3", "3:4", "18446744073709551616:5")
  validation keys = ("0:1", "1:2")
shared keys = none
exact shared decisions from the duplicated hand = 40
```

Hand numbers 1 and 5 also have the same dealer rotation. This is a whole
repeated smazzata crossing the split, not merely a coincidental equal
feature row from two different games.

**Independent constructor/container reproduction:** take a legitimate hand
from a `(0,1)` dataset, copy it with `dataclasses.replace`, rename only its
hand/sample keys, and build `ImitationDataset(config=original.config,
hands=(original_hand, renamed_clone))`. Construction, save, digest validation
and load all accept it. Loaded actual hand seeds are `[0,0]` while config
seeds are `(0,1)`; a 50/50 split again has 40 exact shared decisions. The
constructor checks unique keys but not distinct effective seeds/deals or
consistency of actual hand provenance with the config. Both trainers trust
this dataset and log nominally disjoint keys.

**Required correction:** define and validate a canonical deal identity and
use it for split hygiene, including generated datasets, public constructors,
loaded datasets and directly constructed `DatasetSplit`s. At minimum,
reject generation-seed aliases (for example enforce a documented 64-bit
seed domain) and duplicate actual deal provenance despite renamed keys;
validate the relationship between hand seed metadata and generation config.
Do not change the already frozen P04 RNG to solve this local contract issue.
Reject invalid duplicates or keep every instance of the same deal together.
Add regressions for both reproductions and trainer splits. Keep tests based
on deal identity; do not ban legitimate coincidental feature-row equality
between genuinely different hands. Revise ADR/schema/version and digest
fixtures if the chosen identity contract requires it, then repeat CP07.

### B2 — P1: public `.asso` comparison runs in the caller and bypasses isolation/budgets

Locations: `src/asso/lab/__main__.py:188`,
`src/asso/lab/compare.py:41`, `src/asso/lab/export.py:177`.

`python -m asso.lab compare --model PATH ...` reads an arbitrary supplied
`.asso` file, then `development_comparison` constructs a direct
`NumpyBackend` through `package_agent_factory`. The graph executes in the
command process. No `IsolatedScorer`, effective decision/memory budget,
strict policy, explicit diagnostic opt-in or enforced isolation facts are
used in that path. Static graph/archive checks remain, but they do not
establish a running process's memory/time boundary.

The accepted runtime contract distinguishes trusted didactic in-process
helpers from execution of supplied model artifacts. Lab comparison being
**development/descriptive** describes its statistical status; it does not
make an arbitrary `.asso` input trusted or enforce its manifest limits.
A byte-level API helper documented as in-process is also exposed, but the
blocking entry point here is the public file-loading comparison command.

**Independent bounded evidence:** build a benign conformant package with
`decision_ms=1`, `memory_mib=64`; wrap `NumpyBackend.score` only to record its
PID and inject 25 ms of controlled delay before normal scoring. A one-seed
comparison completes both hands successfully. All **40 model calls execute
in the caller PID**, and each observed call lasts at least **25.213 ms**.
No runtime timeout applies, even allowing the P05 reference multiplier of
10. This instrumentation demonstrates the missing boundary/deadline; it is
not a claim that the benign graph itself naturally takes 25 ms. No expansion
graph, host memory exhaustion or network operation was used.

**Required correction:** route the public supplied-package comparison path
through the existing isolated scorer with effective manifest/runtime
budgets, strict by default and explicit diagnostic support where needed.
Own and clean up workers for the full comparison, fail closed on timeout /
worker failure, and record the actual backend/isolation/budget used alongside
the descriptive comparison. A separately named, explicitly trusted teaching
helper may remain in-process; it must not be the implicit execution path for
arbitrary `.asso` file inputs. Add subprocess/PID, timeout, failure/cleanup
and platform-mode regressions; keep legal-play and seeded comparison
coverage. Update ADR-0009 so the execution boundary is unambiguous.

## Non-blocking notes

### N1 — record the environment and qualify timing-limited reproducibility

`TrainResult.to_dict`/the CLI log record the trainer version and configuration,
but not Python/NumPy/torch build, BLAS/thread settings or platform. The run
identity is described as environment-scoped, yet a saved log alone cannot
identify that environment. Include an environment fingerprint in the run
log (and define whether it contributes to identity). Also qualify the claim
that `(dataset, config, environment)` fully determines weights when the soft
wall-clock budget binds: different scheduling can stop at different epoch
boundaries. The actual epoch count/weights already make the observed run
traceable; full reproducibility should be conditional on the same completed
epoch/update count or an unexpired time budget.

### N2 — `NumPyMlp.layers()` promises copies but returns aliases

`numpy_net.py:207` describes fresh copies, but `np.ascontiguousarray` returns
the existing array when it is already contiguous float32. Independent
`np.shares_memory(net.layers()[0][0], net.layers()[0][0])` is true. Callers can
change the live network through a supposedly detached snapshot, or observe
later training updates through it. Return copies or explicitly document
shared views and apply the intended ownership/read-only policy consistently.

### N3 — stale evidence details

The report's 19-entry hash table has 18 matching prefixes; the step-document
prefix is `16a630732147114f`, not `5011ec11a65175a4` (it changed with CI notes).
All 17 Python file prefixes match. Correct the per-file test counts to the
collected values above; total 55 is correct. The exact-HEAD CI run is
`46495174624`, newer than those already recorded. These documentation issues
do not explain or negate B1/B2.

## Required re-check / merge gate

- [ ] B1 effective deal identities/config consistency validated across generate/load/split; zero actual deal overlap verified.
- [ ] B2 public model-file comparison contained with enforced budgets and explicit modes.
- [ ] N1–N3 addressed or explicitly dispositioned.
- [ ] Independent review PASS on the revised implementation SHA.
- [ ] Human sign-off on ADR-0009 (dataset/trainer identities, optional torch closure, reproducibility boundary).
- [ ] P07 APPROVED, followed by merge only after the gates above.

## Re-check — rework `b86f249`, submitted HEAD `61a1ea7` (2026-12-01)

| Field | Value |
|---|---|
| Reviewer | Codex, independent reviewer; no implementation changes authored |
| Reviewed HEAD | `61a1ea7dadf4459dc94349bf38258cf834bef6da` |
| Reworked implementation | `b86f249` |
| Verdict | **FAIL — B1 remains open on the link between samples and claimed deal provenance** |

### Repeated checks

Same Linux Python 3.12.14 venv and exact dependency pins as the first review,
including torch 2.15.0+cpu. Tests/probes/reference use
`OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1`.

| Check | Result |
|---|---|
| `.venv/bin/python -m pytest` | **792 passed, 4 skipped in 117.56s** |
| `.venv/bin/python -m ruff check .` | All checks passed! |
| `.venv/bin/python -m ruff format --check .` | 105 files already formatted |
| `.venv/bin/python -m mypy` | Success: no issues found in 103 source files |
| `.venv/bin/python -m pip check` | No broken requirements found |
| `git diff --check 9e1bf37..HEAD` | Clean |
| Independent credential-pattern scan | **157 tracked files, no matches** (same bounded patterns as original review) |

All 22 changed paths were inspected; dependency pins and lower-layer runtime
implementation are unchanged. Four skips are platform-specific strict-mode
rejection cases on this Linux host; the strict comparison path does execute.
The report's hash table matches five committed LF files and thirteen files
only after rendering them as Windows CRLF; the step-document hash still does
not match either form (N3). This does not indicate thirteen code mismatches,
but the hash basis needs to be explicit.

Exact submitted-HEAD CI independently verified:
[run 46587692086](https://github.com/pietropassantini/asso-ai/actions/runs/46587692086),
SHA `61a1ea7dadf4459dc94349bf38258cf834bef6da`, success. Quality Python
3.12/3.14, Secret scan and Dependency inventory all succeeded; every
inspected step succeeded. The report's pending-push note is stale: the
review fetched this published HEAD, newer than its cited `46511214648`.
There is no outstanding push/CI blocker on this revision.

### Corrections confirmed

| Finding | Disposition |
|---|---|
| B1 — effective deal identity | **Partially corrected.** 64-bit seed range, duplicate deal ids and seed/number/id metadata consistency are enforced. The original alias and unchanged-provenance clone are rejected. The samples themselves remain unbound to that provenance; see reproduction below. |
| B2 — caller execution | **Resolved.** Public comparison now owns an isolated worker, applies the effective manifest/runtime budget, defaults to strict, exposes diagnostic mode and execution facts, and closes on success/failure. |
| N1 — environment/reproducibility | **Resolved.** Logs capture Python/platform/NumPy/torch and thread variables; fingerprint is explicitly outside numerical run identity, and time-budget reproducibility is conditional on the completed epoch count. |
| N2 — weight snapshot aliases | **Resolved.** `layers()` uses real copies; detached-storage regression passes. |
| N3 — evidence hygiene | **Partially resolved.** New run/count evidence exists, but mixed LF/CRLF hash bases and the stale step hash/push note remain minor documentation issues. |

The implementer's adapted `experiments/p07/reviewer_probes.py` was run and
all its checks pass: the original seed alias and renamed clone are rejected;
the comparison records a child PID with zero caller-side backend calls;
a real slow-model comparison fails closed at a 1 ms decision budget
(observed total including startup/cleanup 0.39 s). Those positive results do
not cover the remaining copied-samples variant of B1.

Independently, both **strict ONNX** and **diagnostic NumPy** comparisons
completed two hands with caller-side scoring methods replaced by failure
sentinels. Both used the manifest's **50 ms / 64 MiB** effective budgets;
strict certification was true only in the strict run. Captured worker facts
showed cap minus import baseline = 64 MiB, and the worker process and workdir
were gone on return. The submitted actual-timeout and failure-cleanup
regressions also execute and pass.

### Reference pipeline repeated

The complete default reference script was copied outside the checkout and
executed again, preserving the submitted JSON. It completed successfully:

- Dataset `asso-imitation-0.2.0`: 200 hands, digest
  `db406fbd6d8b9d36258ae7ca559900b0d2200158f4b031928e20db06245d34b5`,
  **identical to submitted rework evidence**.
- NumPy: 20 epochs, final validation accuracy **0.963750**, strict runtime
  validation valid/certified, conformance **240 decisions / 6 hands PASS**.
- Contained strict ONNX development comparisons: Random **63/0/1**,
  mean difference **+6.703125**; Classic **27/7/30**, mean difference
  **-0.046875**, each on 64 hands. Isolation and budget facts accompany
  the results. No P10 strength conclusion is implied.
- PyTorch: four epochs and identical repeated run in this environment;
  exported model conformance **160 decisions / 4 hands PASS**.

The ordinary generated reference dataset is coherent. The remaining finding
concerns other inputs that the public dataset constructors/loader/trainer
accept as coherent and split safely, despite carrying duplicated contents.

### Remaining B1 — P1: valid metadata can label another deal's decision rows

Locations: `src/asso/lab/dataset.py` (`_check_deal_provenance`, `_rebuild`,
`DatasetSplit`), plus the trainer's trust in those checked ids.

The new check re-derives a deal id from the **claimed seed/hand number**, but
never verifies that the **recorded samples** belong to that deal. This turns
the seed into a second label for split purposes: copied samples can retain
another, fully valid hand's provenance and pass every check.

**Independent bounded reproduction using only public dataclasses/APIs:**

1. Generate a valid five-hand Classic dataset with seeds `(0,1,2,3,4)`.
2. Keep the fifth hand's correct `seed=4`, `hand_number=5`, `deal_id`, and
   `hand_key="4:5"` unchanged. Replace only its samples with copies of the
   first hand's samples, updating each sample's key to `"4:5"`.
3. Rebuild `ImitationDataset`, save it with its correctly recomputed digest,
   and load it. **All stages accept it.**
4. Split with `val_fraction=0.4, seed=1` and run one NumPy training epoch.

Observed result:

```
accepted_roundtrip: true
distinct_claimed_deals: 5
train_keys: ("2:3", "3:4", "4:5")
validation_keys: ("0:1", "1:2")
shared recorded deal ids: none
exact duplicated decisions across train/validation: 40
training epochs completed: 1
training record's reported deal overlap: false
```

The first and fifth hand positions have the same dealer rotation, so this
also preserves the expected seat/move-number pattern. Their 40 recorded
observations/candidates/teacher targets are identical; this is a complete
copied hand, not a coincidental equal feature row in different deals. The
fifth hand's physical cards encoded in the samples are from seed 0, while
the accepted provenance and logged id say seed 4.

This continues the original B1 requirement that deal identity follow the
data rather than renamed labels. Checking metadata against other metadata
does not establish the necessary link. It also contradicts the rework's
claim that every hand proves which physical deal its samples came from.

**Required correction:** bind the canonical deal identity to the recorded
hand data, not only to its declared seed. For example, validate each seat's
initial own-hand features against the seeded physical deal, or replay and
re-encode the stored hand using verifiable source observations/actions.
Choose an explicit contract appropriate to this local teaching artifact;
a cryptographic signature or generic hostile-file hardening is not required.
At minimum the complete-hand copy above must be rejected before training
or grouped with its actual source deal so it cannot cross the split.
Run the same consistency check through public construction and load; retain
seed/id range, duplicate-id and split checks already implemented. Add the
reproduction as a regression including save/load and trainer consumption.
Do not reject ordinary coincidental equality of individual rows from
legitimately different deals. Update the schema/version if the chosen
representation requires it, then repeat the independent check.

### Round 2 review / merge gate (superseded by the final re-check below)

- [x] Original seed-alias and unchanged-provenance clone rejected.
- [x] B2 isolated comparison/budgets/modes/cleanup independently verified.
- [x] N1/N2 corrected and verified; standard reference pipeline reproduced.
- [ ] B1 recorded samples verifiably bound to their deal identity; copied-hand variant rejected or safely grouped before training.
- [ ] N3 evidence details corrected or explicitly dispositioned.
- [ ] Independent reviewer PASS on the revised implementation SHA.
- [ ] Human sign-off on ADR-0009 revision R1/new dataset/trainer contracts.
- [ ] P07 APPROVED, followed by merge only after the gates above.

At the time of round 2 no implementation change, ADR acceptance, approval or
merge had been performed: P07 was WAITING_INDEPENDENT_REVIEW and ADR-0009
Proposed. The R2 implementation and the human gate below resolved both.

### Reproducible remaining-B1 probe

Save outside the repository and run from its root with the dev venv and
`PYTHONPATH=src`. It uses only five hands and one small training epoch;
temporary artifacts are removed. It asserts the defect on the reviewed
revision and should assert rejection/safe grouping after the fix.

```python
from dataclasses import replace
from pathlib import Path
import tempfile
from asso.lab import DatasetConfig, generate_dataset, ImitationDataset, TrainConfig, train_numpy

def identity(sample):
 return sample.rows.shape,sample.row_bytes(),sample.action_ids,sample.target

source=generate_dataset(DatasetConfig(seeds=(0,1,2,3,4)))
first,fifth=source.hands[0],source.hands[4]
# Retain the fifth hand's correct seed, number and real deal id, but insert
# copies of the first hand's samples under the fifth hand's label.
replaced=replace(fifth,samples=tuple(replace(s,hand_key=fifth.hand_key) for s in first.samples))
dataset=ImitationDataset(config=source.config,hands=(*source.hands[:4],replaced))
with tempfile.TemporaryDirectory(prefix='p07-recheck-') as tmp:
 path=Path(tmp)/'copied.assodset';dataset.save(path);loaded=ImitationDataset.load(path)
 split=loaded.split(val_fraction=.4,seed=1)
 shared=set(map(identity,split.train.samples))&set(map(identity,split.validation.samples))
 assert len(shared)==40
 assert set(split.train.deal_ids).isdisjoint(split.validation.deal_ids)
 result=train_numpy(loaded,TrainConfig(hidden=(8,),epochs=1,val_fraction=.4,split_seed=1))
 print({'accepted_roundtrip':True,'distinct_claimed_deals':len(set(loaded.deal_ids)),
        'train_keys':split.train.hand_keys,'validation_keys':split.validation.hand_keys,
        'duplicate_decisions':len(shared),'training_epochs':result.epochs_run,
        'recorded_deal_overlap':bool(set(result.train_deal_ids)&set(result.val_deal_ids))})
```

## Final re-check — R2 `3b08198`, submitted HEAD `a97f302` (2026-12-01)

| Field | Value |
|---|---|
| Reviewer | Codex, independent reviewer; no implementation changes authored |
| Reviewed HEAD | `a97f3029af5ab9849c286e16f8f553e73a169ece` |
| R2 implementation | `3b08198` |
| Verdict | **PASS — B1/B2 and N1–N3 resolved in the reviewed scope** |

### Independent verification

Same Linux Python 3.12.14 venv and exact dependency pins as the earlier
reviews, including torch 2.15.0+cpu. Tests/reference/probes use
`OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1`.

| Check | Result |
|---|---|
| `.venv/bin/python -m pytest` | **798 passed, 4 skipped in 165.17s** |
| `.venv/bin/python -m ruff check .` | All checks passed! |
| `.venv/bin/python -m ruff format --check .` | 105 files already formatted |
| `.venv/bin/python -m mypy` | Success: no issues found in 103 source files |
| `.venv/bin/python -m pip check` | No broken requirements found |
| `git diff --check 5f9ef55..HEAD` | Clean |
| Report hash table, committed LF content | **20/20 match** |
| Independent credential-pattern scan | **157 tracked files, no matches** (same bounded patterns as original review) |

All ten changed paths were inspected: semantic trace verification and its
public export, dataset regressions, adapted probes and updated
schema/evidence/docs. Dependencies and lower-layer implementations remain
unchanged. Four inherited platform-specific strict-rejection cases are
skipped on Linux; torch and strict runtime/comparison tests execute.

Exact submitted-HEAD CI independently verified:
[run 46596044533](https://github.com/pietropassantini/asso-ai/actions/runs/46596044533),
SHA `a97f3029af5ab9849c286e16f8f553e73a169ece`, completed **success**.
Quality Python 3.12/3.14, Secret scan and Dependency inventory all succeeded;
every inspected step succeeded. The report's local-only/pending-push R2
note describes the implementer's earlier environment and is superseded by
this fetched published HEAD and its green CI. No push/CI blocker remains.

### B1 closure: samples are bound to their physical deal

`DatasetHand.__post_init__` now calls `verify_hand_trace`. Starting from the
seeded initial engine state, it consumes each seat's recorded actions in
move order, rebuilds every acting-seat observation, re-encodes all legal
candidates and compares candidate ids and float32 rows against the stored
sample. It also checks missing/extra/repeated/out-of-order decisions. The
loader reconstructs each `DatasetHand` through the same check, so digest
validation alone can no longer admit a relabelled copy. Existing seed-domain,
metadata/deal-id consistency and split disjointness checks remain.

Dataset/container contracts are explicitly bumped to **0.3.0**; older
0.2.0 files are rejected and must be regenerated. The added replay/encoding
cost is documented. Trainer record contracts remain 0.2.0.

Independent probes repeated the last failing variant and exercised the
loader without relying on the constructor to reject the fixture:

| Probe | Result |
|---|---|
| Copy all first-hand decisions under the fifth hand's correct seed/number/deal-id/key | **DatasetError at construction**, candidate moves do not match the claimed deal |
| Build a ZIP with consistent sample arrays/header and a correctly recomputed digest carrying that copy | **DatasetError during load**, after the digest check, from semantic trace verification |
| Change one finite feature in a genuine hand | **DatasetError**, encoded rows differ from that deal's observations |
| Genuine five-hand dataset: save/load/digest/split/one NumPy epoch | **Pass**, five hands and one completed epoch, no shared deal ids |

The crafted loader probe used ordinary JSON/NPY/ZIP construction to copy
hand-one rows, offsets, targets, seats, moves and sample metadata into
hand-five entries while retaining the fifth hand's valid deal provenance.
The header digest was recomputed over the exact revised header/array bytes.
This tests the actual semantic loader boundary, not just rejection of a bad
checksum. No hostile memory allocation or external network was used.

This closes the original alias/clone issue and the copied-samples variant
from the first re-check. Coincidental equal rows from genuinely different
deals remain legal; validation follows the actual complete hand trace.

### Retained corrections and end-to-end evidence

B2's public isolated comparison, effective budgets, strict/diagnostic modes,
timeout/failure cleanup and trusted-only teaching helper remain unchanged
and their regressions pass. N1's environment logging/conditional
reproducibility and N2's detached weight copies remain green. N3's hash basis
is now explicit and all twenty listed artifacts match committed content;
the new exact-HEAD CI/publication evidence is recorded above.

The full default reference script was copied outside the checkout and run
again without overwriting the submitted JSON:

- Dataset: **200 hands / 8,000 decisions**, digest
  `4d1a0dfaa4048bbb6e6b6ee850c9d0b77bdfba5dbdb69a7601ac34384a91fee3`,
  identical to submitted 0.3.0 evidence.
- NumPy: **20 epochs**, validation accuracy **0.963750**; strict runtime
  validation valid/certified; legal-play conformance **240 decisions /
  6 hands PASS**.
- Torch: **4 epochs**, repeated run identical within this environment;
  exported-model conformance **160 decisions / 4 hands PASS**.
- Contained development comparisons: Random **63/0/1**, mean difference
  **+6.703125**; Classic **27/7/30**, mean difference **-0.046875**, each
  on 64 hands. These remain descriptive measurements, not P10 claims.

No new blocking finding was identified in the changed scope. Historical
FAIL gates/probes above apply to their earlier revisions; this final gate
supersedes them.

### Final review / merge gate

- [x] B1 physical deal identity and sample binding corrected and independently verified through construction/load/training.
- [x] B2 contained public comparison and budgets retained and verified.
- [x] N1–N3 addressed/dispositioned; reference pipeline and exact-HEAD CI green.
- [x] Independent technical review PASS on submitted implementation `a97f302`.
- [ ] Human sign-off on ADR-0009 revisions R1/R2: optional torch policy and pins, dataset/container 0.3.0 with replay validation, trainer 0.2.0/reproducibility, contained comparison contract.
- [ ] P07 APPROVED, followed by merge only after the human gate.

No implementation change, ADR acceptance, P07 approval or merge was performed
by the reviewer. ADR-0009 remains Proposed; P07 stays
WAITING_INDEPENDENT_REVIEW pending human sign-off.

## Original reproducible bounded independent probes

Save as `reviewer_p07_probes.py` outside the repository. From its root:

```bash
OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 PYTHONPATH=src:. \
  .venv/bin/python /absolute/path/reviewer_p07_probes.py
```

The model is a benign original test graph and the only injected cost is
40 bounded 25 ms sleeps; all arrays/datasets are small and temporary files
are removed. The script asserts the broken behavior on this reviewed SHA;
it must be adapted to assert rejection/containment after correction.

```python
import os
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import numpy as np

from asso.lab import DatasetConfig, ImitationDataset, development_comparison, generate_dataset
from asso.runtime import NumpyBackend, write_package
from tests.runtime_support import demo_model


def sample_identity(sample):
    return sample.rows.shape, sample.row_bytes(), sample.action_ids, sample.target


def overlaps(split):
    return len(set(map(sample_identity, split.train.samples)) &
               set(map(sample_identity, split.validation.samples)))


def main():
    dataset = generate_dataset(DatasetConfig(seeds=(0, 1, 2, 3, 2**64), teacher='classic'))
    first, alias = dataset.hands[0], dataset.hands[4]
    assert all(sample_identity(a) == sample_identity(b)
               for a, b in zip(first.samples, alias.samples, strict=True))
    split = dataset.split(val_fraction=.4, seed=1)
    assert set(split.train.hand_keys).isdisjoint(split.validation.hand_keys)
    assert overlaps(split) == 40
    print('SEED_ALIAS', first.hand_key, alias.hand_key, 'cross_split_duplicates', overlaps(split))

    source = generate_dataset(DatasetConfig(seeds=(0, 1)))
    first = source.hands[0]
    clone = replace(first, hand_key='renamed', samples=tuple(
        replace(sample, hand_key='renamed') for sample in first.samples))
    duplicated = ImitationDataset(config=source.config, hands=(first, clone))
    with tempfile.TemporaryDirectory(prefix='p07-review-') as tmp:
        path = Path(tmp) / 'duplicate.assodset'
        duplicated.save(path)
        loaded = ImitationDataset.load(path)
        split = loaded.split(val_fraction=.5, seed=0)
        assert overlaps(split) == 40
        print('LOADED_DUPLICATE', loaded.hand_keys, 'seeds', [h.seed for h in loaded.hands],
              'config_seeds', loaded.config.seeds, 'cross_split_duplicates', overlaps(split))

    raw = write_package(demo_model(3), name='review-benign',
                        model_card='Original reviewer test model.', decision_ms=1, memory_mib=64)
    original = NumpyBackend.score
    calls = []

    def tracked(self, rows):
        start = time.monotonic()
        time.sleep(.025)
        scores = original(self, rows)
        calls.append((os.getpid(), (time.monotonic() - start) * 1000))
        return scores

    with patch.object(NumpyBackend, 'score', tracked):
        result = development_comparison(raw, 'random', seeds=[1])
    assert len(calls) == 40 and {pid for pid, _ in calls} == {os.getpid()}
    print('CALLER_EXECUTION', 'calls', len(calls), 'same_pid', True,
          'declared_ms', 1, 'minimum_observed_ms', round(min(t for _, t in calls), 3),
          'completed_hands', result.hands_played)


if __name__ == '__main__':
    main()
```

## Human gate — 2026-12-01

| Field | Value |
|---|---|
| Decision | **Sign-off given**: "Review PASS ADR 0009 approvato" |
| ADR-0009 | **Accepted** (revisions R1/R2 folded into the decision; final version identifiers only) |
| P07 | **APPROVED**, merged into `main` as `4d6a6c4` (branch head `fcdcdeb`) |

What the human gate approved, in the reviewer's terms:

- **Optional torch policy and exact pins** — `asso[lab]` extra with
  `torch==2.15.0+cpu` and its closure from the official CPU index; the NumPy
  path stays complete without it.
- **Dataset/container `asso-imitation-0.3.0` / `asso-dataset-0.3.0`** — deal
  identity (64-bit seed domain, canonical deal id, provenance checks) and the
  replay/re-encode trace binding at construction and load.
- **Trainer `asso-numpy-train-0.2.0` / `asso-torch-train-0.2.0` and the
  reproducibility boundary** — environment fingerprint recorded outside the
  run digest, time-budget reproducibility conditional on the completed epoch
  count.
- **Contained comparison `asso-lab-compare-0.1.0`** — supplied `.asso` files
  run in the isolated worker with effective budgets, strict by default,
  diagnostic only on explicit request, execution facts recorded.

Housekeeping performed for the acceptance: ADR-0009 re-stated with the final
contract values and a compact revision-history table, and superseded `0.x`
references removed from the lab docstrings and the step document. Post-merge
verification on `main`: suite **798 passed / 4 platform skips**,
`ruff check`, `ruff format --check` and `mypy` green.
