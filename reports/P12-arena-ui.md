# P12 — Arena UI · implementation report

Branch `p12-arena-ui`, implementation commit `527b570`, remediation commit
`5dd44c7` (base `main` @ `224d01d`). Status **APPROVED**: independent
recheck **PASS** on `9be4813` (review `bd01831`, CI run `47066081534` green
on all six jobs) and human sign-off on 2026-12-04 ("review pass, adr
approvato"): ADR-0014 **Accepted**. Status **DONE**: merged into `main` as
`b3d36b9`; exact-merge CI run 138 (`47295612631`) green on all six jobs. PASS is **not** declared
here: it needs an independent review and a human sign-off on ADR-0014.

## Scope delivered

| Area | Deliverable |
|---|---|
| API (P11 extension) | `GET /api/v1/me`, `GET /api/v1/tournaments/{id}/plays`, `GET /api/v1/tournaments/{id}/plays/{n}` (`src/asso/arena/replay.py`, `api.py`, `schemas.py`, `errors.py`: `replay_unavailable` 409, `play_not_found` 404) |
| UI | `web/` Angular 22.3: Accesso, Arena (home), Tornei, Dettaglio torneo (classifica con IC, risultati, confronti, verifica/certificazione, partite, iscrizione, avvio), Replay (tavolo del concept), Le mie AI (upload `.asso`), Dashboard docente (KPI, nuovo torneo, job, audit) |
| Responsive | 3 colonne ≥1240 px; tavolo a tutta larghezza + pannelli 2 colonne su tablet; 1 colonna, navbar a hamburger, tabelle a schede, mani avversarie compattate su telefono |
| Tooling | exact pins + `package-lock.json` (sha256 `63c680bd…fd848`), Prettier, Vitest, CI job `web` (Node 24: `npm ci`, format, tests, prod build) |
| Demo | `python -m experiments.p12.seed_demo` (real `run_bench` + `verify_report` reports) |

Decisions and deviations (ADR-0014, Proposed): Angular 22 instead of the
P00 placeholder "Angular 18"; no Sirio WebKit (third-party design system),
original theme and SVG cards; bearer in `sessionStorage`; table = replay
viewer because human play is P1.

## Commands and outcomes (Windows 11, Python 3.14.0, Node 24.19.0, npm 11.17.0)

| Command | Outcome |
|---|---|
| `.venv/Scripts/python -m pytest` | **1182 passed, 10 skipped, 16 deselected** (818 s) |
| `.venv/Scripts/python -m pytest tests/test_arena/test_arena_replay.py` | 11 passed |
| `.venv/Scripts/python -m ruff check .` | All checks passed |
| `.venv/Scripts/python -m ruff format --check .` | 177 files already formatted |
| `.venv/Scripts/python -m mypy` | no issues in 166 source files |
| `npm run format:check` (web) | all files formatted |
| `npm run test:ci` (web) | **6 files, 29 tests passed** |
| `npm run build:prod` (web) | OK, initial 310.7 kB raw / 85.1 kB transfer, no budget warnings |

PostgreSQL integration and the strict CP11 demo were not run locally
(Linux/PostgreSQL, CI only); the new endpoints are read-only and covered on
SQLite.

## Tests added

- **Positive**: replay rebuilds 41 frames, card conservation per move,
  published points = replayed score; student reads plays/replay of a
  completed tournament; `/me` for each role; UI renders the table with 10
  face-up cards and 30 backs; admin enroll + start; ReplayView log, score,
  reveal toggle; tournament form/upload validation.
- **Negative**: 409 before completion (no hand data in body), holdout and
  log-less reports refused, tampered log refused, out-of-range 404, other
  edition 404, anonymous/invalid token 401; UI shows no card on 409;
  rejected login not stored; bearer never sent off-origin; open-redirect
  `next` refused; bad archives/labels refused.
- **Regression**: UI fixture equals the API output
  (`test_ui_fixture_matches_the_api_contract`, fixture sha256
  `0f942cec…7a236`); enrollment tab hidden after start (bug found during E2E);
  only viewpoint hand visible by default.

## E2E (manual, in-app browser, seed demo)

Student: login → home → Neural Cup → leaderboard → replay (desktop
1440×900, tablet 768×1024, phone 375×812), final frame 4–2 consistent with
category outcomes. Coach: redirect to login with `next`, upload of a demo
`.asso` (202, "In validazione"). Admin: dashboard, enroll two models, start
(job `pending`, status "In corso", tab Iscrizione removed). No runner on
Windows (strict isolation is Linux-only, ADR-0013), so validation jobs stay
queued locally.

## Secrets and dependencies

- Demo credentials are generated at run time into `var/p12-demo/` (gitignored);
  none in the repository. `tests/test_secrets.py` green; gitleaks runs in CI.
- Web dependencies (exact): @angular/* 22.3.2 (cli/build 22.3.0), rxjs 7.8.2,
  tslib 2.9.1, typescript 6.0.3, vitest 5.1.2, jsdom 31.0.1, prettier 3.10.1.
  npm reported install scripts of esbuild/lmdb/msgpackr-extract as not
  approved (npm allow-scripts); the build works with the prebuilt platform
  packages.

## Limits

- Draft tournaments expose an empty roster until start (P11): the UI confirms
  each enrollment but cannot list pending ones.
- A coach can enroll only models they uploaded; others give a clear error.
- Replays only for development tournaments; official holdout plays are not
  viewable by design.
- No live view of running matches; no human play (P1).
- Deployment/TLS/reverse proxy are P13.

## Remediation of the FAIL review (`2248c31`, reviewed `72fd96f`)

| Finding | Fix (`5dd44c7`) | Evidence |
|---|---|---|
| **B1** late responses render the wrong replay (and unguarded reads in tournament detail) | `web/src/app/core/request-scope.ts`: `reset()` cancels every in-flight read and opens a new generation, `run()` delivers only current-generation answers, `dispose()` on destroy. `ReplayPage.load` resets view, tournament metadata, play total and step together; `TournamentDetailPage.load` resets tournament, leaderboard, results, plays (items/total/offset/note), entrants, notices; plays paging has its own scope; enroll/start are not aborted (`cancel: false`) but stale answers are ignored. | New Vitest regressions with out-of-order `HttpTestingController` delivery: completed → running tournament (old requests cancelled, 0 cards, alert, current title), play 0 → play 1 (only play 1 shown), destroy cancels reads, detail route change drops published data, stale plays page cancelled; `RequestScope` unit tests. **All 5 component regressions fail on the previous code** (checked by stashing the fix: 5 failed / 33 passed) and pass now. |
| Hardening: non-forfeit with truncated log | `asso.arena.replay._check_completed`: a non-forfeited play must end the hand, match the recorded `final_digest`, have recorded points and match them (as `verify_report`); forfeits keep frames and `score: null`. | `test_truncated_non_forfeit_log_is_refused`, `test_non_forfeit_final_digest_and_points_must_match` (both fail on the previous code), `test_legitimate_forfeit_is_still_replayed_without_score` (real P10 forfeit). |

Remediation checks (Windows, Python 3.14.0, Node 24.19.0):

| Command | Outcome |
|---|---|
| `pytest tests/test_arena/test_arena_replay.py` | 14 passed |
| `ruff check .`, `ruff format --check .`, `mypy` | green (177 files formatted, 166 sources) |
| `npm run format:check`, `npm run test:ci` | formatted; **7 files, 38 tests passed** |
| `npm run build:prod` | OK, 310.71 kB raw / 85.09 kB transfer |
| full `pytest` | **1185 passed, 10 skipped, 16 deselected** |

The manual browser walkthrough was not repeated for this remediation (the
fix changes request lifecycle only; covered by the component tests above).
