# Independent review — P07 (Dataset e training supervisionato)

| Field | Value |
|---|---|
| Reviewer | Codex, independent reviewer; authored none of the implementation |
| Step / checkpoint | P07 / CP07 |
| Branch | `p07-lab-supervised` |
| Reviewed HEAD | `7fe3c3aceb45ef17f4e7f51ada7959dcead53dcd` |
| Implementation | `6924d8d66a3f57ecbc49dcd370e61f7e37b2cf40` |
| Base main | `dc67e1e` (P06 approved and merged) |
| Date | 2026-11-30 |

## Verdict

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

## Reproducible bounded independent probes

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
