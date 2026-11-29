# Review — P00 (Bootstrap e sanificazione)

Independent review per `docs/review/TEMPLATE.md`. The implementer never
reviews their own step: this review was produced by a separate agent session
that authored none of the implementation commits under review.

| Field | Value |
|-------|-------|
| Reviewer | pi coding agent — independent review session (distinct from the implementer session) |
| Step | P00 |
| Branch | p00-bootstrap |
| Commit | 03443551a60a26bdf27ee45e4f896e5ae99627ad (branch HEAD; reviewed range `main..p00-bootstrap`, 4 commits) |
| Date | 2026-11-29 |

## Verdict

- [ ] PASS
- [x] FAIL
- [ ] WAITING_INDEPENDENT_REVIEW (re-check)

**FAIL is procedural, not a quality rejection.** Every locally verifiable
requirement of P00 is green (see evidence below). The single blocking finding
is the missing execution evidence for CP00's "CI verde" criterion, which the
implementer themselves declared unclaimable ("do not claim CP00"). Per
AGENTS.md — "never declare PASS without evidence" — a PASS here would
authorize a merge certifying a checkpoint criterion with zero evidence.

## Required evidence (repeat, do not trust the report)

All commands re-executed by the reviewer, in both the working repo and a
**fresh clone** of `p00-bootstrap` (new venv, `pip install -e ".[dev]"`).

- [x] Re-run the suite and show output:
  `pytest` → **8 passed** · `ruff check .` → All checks passed! ·
  `ruff format --check .` → 11 files already formatted ·
  `mypy` → Success: no issues found in 11 source files ·
  `pip check` → No broken requirements found.
  Identical results in the clean clone (install → 8 passed → lint/format/type
  all green): "clone pulito installabile" **VERIFIED**.
- [x] Verify PRD/checkpoint CP00 requirements against this step:
  - *Clone pulito installabile* — VERIFIED (fresh clone, fresh venv, editable
    install, suite green; `import asso` + all 7 subpackages OK, version 0.1.0).
  - *CI verde* — **NOT VERIFIABLE**: repo has **no remote** (`git remote -v`
    empty); the workflow has never executed. `ci.yml` parses (yaml), jobs =
    quality (matrix 3.12/3.14) / secrets (gitleaks) / inventory, and mirrors
    the local commands exactly — but a configured workflow is not a green run.
  - *Secret scan e inventario dipendenze* — VERIFIED: reviewer's independent
    scan of all 31 tracked files with its own pattern set (AWS keys, GitHub
    PATs, `sk-` keys, PEM keys, Slack tokens, generic api-key/password
    assignments): **no findings**; no `.env`/`.pem`/`.key` files tracked.
    Dependency inventory matches `pip freeze --exclude-editable` byte-for-byte:
    runtime deps **zero**, dev pins exact (pytest==9.0.2, ruff==0.15.15,
    mypy==2.4.1) + 10 transitive packages — identical to the report.
  - *Nessun codice estraneo* — VERIFIED: 31 tracked files; `src/asso/*`
    contains only placeholder `__init__.py` docstrings; structure tests
    enforce no drift; PRD move `docs/ASSO-PRD-v0.1.md → docs/PRD.md` is
    content-identical (diff of blobs at both commits = empty).
- [x] Verify no scope drift: diff `main..p00-bootstrap` touches only
  bootstrap-scope files (governance docs, CI, license, ADRs, templates,
  placeholders, 3 test modules, report, `.gitattributes`, `.gitignore`).
  Nothing from P01+ (no rules, no engine code, no fixtures). 31/31 files
  in scope.
- [x] Verify no secrets: independent re-scan (see above) — clean. The
  implementer's `tests/test_secrets.py` also passes, with the caveat recorded
  in the non-blocking findings below.
- [x] Verify the implementer's claims (`reports/P00-bootstrap.md` honesty):
  - All 7 SHA-256 hashes claimed "at HEAD d57d4a4" recomputed via
    `git show d57d4a4:<file> | sha256sum` — **all 7 match** (pyproject.toml,
    README.md, AGENTS.md, BACKLOG.md, LICENSE, ci.yml, .gitattributes).
  - Verified `d57d4a4..0344355` touches **only** `reports/P00-bootstrap.md`
    (the hash-correction commit): the hash claims remain valid at branch HEAD.
  - Claims "8 tests", "zero runtime deps", "CI matrix 3.12/3.14", "jobs
    quality/secrets/inventory", "ADR-0002 status Proposed" — all confirmed.
  - The report's own declared gaps (CI not green, no remote, main protection
    not enforceable locally, gitleaks `@v2` not SHA-pinned, `py.typed`
    deferred) were each independently confirmed **true**. No dishonest or
    inflated claims found.

## Findings

### Blocking findings (must fix before merge)

1. **CP00 "CI verde" has no execution evidence.** The repository has no git
   remote; `.github/workflows/ci.yml` has never run. CP00 explicitly requires
   "CI verde", and the merge gate requires an independent-review PASS, so
   merging now would certify an unmet checkpoint criterion. Remediation (needs
   human/infra action): push `p00-bootstrap` to the project remote, confirm a
   green run of all three jobs (quality × 3.12/3.14, secrets, inventory) on
   the branch/PR, then request a re-check of this review. The local evidence
   (suite, lint, type check, clean-clone install) makes a green CI highly
   likely, but likely ≠ green.

### Non-blocking findings (improvement notes)

1. **`tests/test_secrets.py` scans the working tree, not the tracked tree.**
   Reproduced during review: in a clean clone with a venv named anything other
   than `.venv`/`venv` (e.g. `.venv-rv`), the test **fails** with false
   positives from third-party files (`mypy-*.dist-info/RECORD`,
   `pip/_vendor/packaging/licenses/_spdx.py`). It passes with the documented
   `.venv` name and would pass in CI (no venv inside the checkout), but it is
   brittle against local artifacts. Recommendation: iterate `git ls-files`
   (tracked files only — the semantic target of a repo secret scan) or expand
   the exclusion list; schedule for a follow-up (P00 amendment or P01), not a
   rework of this branch.
2. **GitHub Actions pinned to mutable tags, not commit SHAs**
   (`gitleaks/gitleaks-action@v2`, `actions/checkout@v4`,
   `actions/setup-python@v5`) — self-reported by the implementer. SHA-pinning
   recommended once the remote exists, as supply-chain hardening.
3. **ADR-0002 (license) is status Proposed.** The code in this branch is MIT
   (fine), but AGENTS.md reserves contract decisions for human sign-off. This
   belongs on the merge-gate checklist below rather than in the step's code.
4. **Hash provenance nuance (informational):** the report's file hashes are
   recorded at `d57d4a4`, while branch HEAD is `0344355`. Verified that the
   intervening commit touches only the report file itself, so the evidence
   stays valid; the report openly documents this. No action needed.

## Merge gate

- [ ] At least one independent reviewer PASS recorded — **not yet**: this
      review records FAIL (1 blocking finding, procedural).
- [ ] Human sign-off for scope/thresholds — pending: ADR-0002 license
      (Proposed → needs explicit human acceptance or documented deferral);
      remote hosting decision (required to unblock finding #1).
- [ ] PR/merge only after APPROVED — **blocked**, no merge. BACKLOG.md P00
      stays `WAITING_INDEPENDENT_REVIEW`.

**Path to PASS (re-check):** (1) create/push the remote, (2) green CI run of
all three jobs on `p00-bootstrap`, (3) human decision on ADR-0002, (4) this
review is re-checked with the CI run as evidence — expected flip to PASS
given that every locally verifiable criterion is already green. BACKLOG then
moves to APPROVED and the branch can merge into protected `main`.
