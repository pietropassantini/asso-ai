# Review — P00 (Bootstrap e sanificazione)

Independent review per `docs/review/TEMPLATE.md`. The implementer never
reviews their own step: this review was produced by a separate agent session
that authored none of the implementation commits under review.

| Field | Value |
|-------|-------|
| Reviewer | pi coding agent — independent review session (distinct from the implementer session) |
| Step | P00 |
| Branch | p00-bootstrap |
| Commit | 9d8cb9672dd94ebf89358a5a0d350ac9d151acef (branch HEAD; original review targeted `0344355`, see Re-check) |
| Date | 2026-11-29 (first review) · 2026-11-29 (re-check, this revision) |

## Verdict

- [x] PASS *(after re-check — see "Re-check" section; original verdict FAIL was procedural, git history preserves it)*
- [ ] FAIL
- [ ] WAITING_INDEPENDENT_REVIEW (re-check)

The single blocking finding of the first review (CP00 "CI verde" without
execution evidence) is **resolved**: the branch is pushed to
`https://github.com/pietropassantini/asso-ai.git` and CI ran green on the
exact branch HEAD — verified by the reviewer directly against the GitHub
Actions API, not by trusting the report.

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
  - *CI verde* — **VERIFIED at re-check**: GitHub Actions API (queried by the
    reviewer) shows workflow "CI" completed with `conclusion=success` on
    `p00-bootstrap` for branch HEAD `9d8cb96` (run 46271698457, 2026-11-29):
    jobs Secret scan ✓, Quality (3.12) ✓, Quality (3.14) ✓, Dependency
    inventory ✓ — every step `success`, none skipped (checkout, setup-python,
    Install, Ruff lint, Ruff format, mypy, Tests, gitleaks, Inventory).
    The run cited by the report (46270327620 @ `f4d814e`) also verified green.
  - *Secret scan e inventario dipendenze* — VERIFIED: reviewer's independent
    scan of all tracked files with its own pattern set: **no findings**; no
    `.env`/`.pem`/`.key` files tracked; CI gitleaks job green (repo public,
    license key not required); dependency inventory matches
    `pip freeze --exclude-editable` exactly: runtime deps **zero**, dev pins
    exact (pytest==9.0.2, ruff==0.15.15, mypy==2.4.1) + 10 transitive.
  - *Nessun codice estraneo* — VERIFIED: 31 tracked files; `src/asso/*`
    contains only placeholder `__init__.py` docstrings; structure tests
    enforce no drift; PRD move `docs/ASSO-PRD-v0.1.md → docs/PRD.md` is
    content-identical (diff of blobs at both commits = empty).
- [x] Verify no scope drift: original diff `main..p00-bootstrap` touched only
  bootstrap-scope files (31/31). The three commits added after the first
  review (`cefedc2`, `f4d814e`, `9d8cb96`) touch only `.github/workflows/ci.yml`
  (trigger broadened from `branches: [main]` to all branches — runs *more*
  checks, weakens none; jobs unchanged) and `reports/P00-bootstrap.md`
  (evidence updates). No implementation code changed since the reviewed tree.
  `main` local = `origin/main` = `879401c`: **no merge happened** before
  APPROVED, as required.
- [x] Verify no secrets: independent re-scan clean; CI gitleaks job green.
- [x] Verify the implementer's claims (`reports/P00-bootstrap.md` honesty):
  - All 7 SHA-256 hashes claimed "at HEAD d57d4a4" recomputed via
    `git show d57d4a4:<file> | sha256sum` — **all 7 match**.
  - Verified `d57d4a4..0344355` touches only `reports/P00-bootstrap.md`.
  - Re-check claim "CI green evidenced … run 46270327620" — **verified true**
    via the GitHub Actions API (run exists, `conclusion=success`, all 4 jobs
    green at `f4d814e`).
  - Claims "8 tests", "zero runtime deps", "CI matrix 3.12/3.14", "jobs
    quality/secrets/inventory", "ADR-0002 status Proposed" — all confirmed.
  - The report's self-declared gaps were each independently confirmed true at
    the time they were declared. No dishonest or inflated claims found.

## Findings

### Blocking findings (must fix before merge)

1. ~~CP00 "CI verde" has no execution evidence~~ — **RESOLVED at re-check**:
   remote attached, branch pushed, green CI verified via API on branch HEAD
   (see Required evidence). No blocking findings remain.

### Non-blocking findings (improvement notes)

1. **`tests/test_secrets.py` scans the working tree, not the tracked tree.**
   Reproduced during review: in a clean clone with a venv named anything other
   than `.venv`/`venv` (e.g. `.venv-rv`), the test **fails** with false
   positives from third-party files (`mypy-*.dist-info/RECORD`,
   `pip/_vendor/packaging/licenses/_spdx.py`). It passes with the documented
   `.venv` name and in CI, but it is brittle against local artifacts.
   Recommendation: iterate `git ls-files` (tracked files only) or expand the
   exclusion list; schedule for a follow-up step, not a rework of this branch.
2. **GitHub Actions pinned to mutable tags, not commit SHAs**
   (`gitleaks/gitleaks-action@v2`, `actions/checkout@v4`,
   `actions/setup-python@v5`) — self-reported by the implementer. SHA-pinning
   recommended as supply-chain hardening (can be done in a later step).
3. ~~**ADR-0002 (license) is status Proposed.**~~ **RESOLVED (2026-11-29)**:
   human sign-off recorded — ADR-0002 accepted as MIT for code + CC BY 4.0
   for original educational materials; status Proposed → Accepted. See the
   Merge gate below.
4. **Hash provenance nuance (informational):** report hashes recorded at
   `d57d4a4` while branch HEAD moved (docs-only commits since); the
   intervening commits touch only report/workflow files, so the evidence
   stays valid. The report openly documents the superseded limits.
5. **`main` branch protection is not configured on the remote yet**
   (cannot be done from a local clone). Recommended before/with the merge so
   future step branches are actually gated.

## Re-check (2026-11-29)

Trigger: implementer follow-up commits `cefedc2` (CI trigger on all branches),
`f4d814e` (report: remote attached), `9d8cb96` (report: green CI evidence).

- `git remote -v` → `origin = https://github.com/pietropassantini/asso-ai.git`;
  `origin/p00-bootstrap` == local HEAD `9d8cb96` (pushed state matches).
- GitHub Actions API, `actions/runs`: 3 runs, all on `p00-bootstrap` (push),
  all `conclusion=success`: #1 `cefedc2` (46270232705), #2 `f4d814e`
  (46270327620 — the run cited by the report), #3 `9d8cb96` (46271698457,
  branch HEAD).
- Per-job, per-step inspection of run #3: Secret scan (gitleaks) ✓,
  Quality 3.12 ✓ (Install, Ruff lint, Ruff format, mypy, Tests all success),
  Quality 3.14 ✓ (same), Dependency inventory ✓ (Install, Inventory). No
  skipped or failed steps.
- Suite re-run locally at HEAD: 8 passed, ruff/format/mypy green (working
  tree identical to `0344355` for all code — only docs/workflow changed).
- Workflow diff since first review: trigger only (`branches: [main]` filter
  removed); job definitions untouched — no gate weakened.
- ADR-0002 status: **Accepted** (2026-11-29 human sign-off) — the only open
  merge-gate item is now main branch protection, an infra action pending
  on the GitHub side.

## Merge gate

- [x] At least one independent reviewer PASS recorded — **this re-check**
      (original FAIL was procedural and is resolved with API evidence).
- [x] Human sign-off for scope/thresholds — **recorded 2026-11-29**: ADR-0002
      accepted as MIT for code + CC BY 4.0 for original educational materials
      (owner: Pietro Passantini). Required before merging.
- [x] PR/merge only after APPROVED — human recorded the ADR-0002 decision
      (2026-11-29); BACKLOG.md P00 → **APPROVED**; ADR-0002 → Accepted;
      `p00-bootstrap` → `main` merge authorized (configure `main` branch
      protection on the GitHub remote with/after the merge).

**Review outcome: PASS.** All CP00 criteria are now evidenced: clone pulito
installabile (fresh-clone install + suite), CI verde (verified via GitHub
Actions API on branch HEAD), secret scan + inventario dipendenze (gitleaks
job + reviewer's independent scan + inventory job), nessun codice estraneo
(structure tests + tracked-file audit). Human sign-off recorded (ADR-0002,
2026-11-29). Remaining human-side infra action: configure `main` branch
protection on the GitHub remote — then the merge can land.
