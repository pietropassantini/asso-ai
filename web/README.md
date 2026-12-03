# web/ — ASSO Arena UI (P12)

Angular 22 single-page app for the Arena: access, tournaments, leaderboards
with uncertainty, published results and verification, frame-by-frame replay
of completed plays, model upload/enrollment and the teacher dashboard.
Responsive from 360 px phones to wide desktops. Design decisions and the API
contract additions are in `docs/ADR/0014-arena-ui.md`.

## Run locally

```bash
# 1. demo data (repository root): SQLite DB + test credentials in var/p12-demo/
python -m experiments.p12.seed_demo
# 2. API on :8000
ARENA_DATABASE_URL=sqlite+aiosqlite:///var/p12-demo/arena.db \
ARENA_STORAGE_DIR=var/p12-demo/storage python -m asso.arena.server --port 8000
# 3. UI on :4200 (proxies /api to :8000, same origin)
cd web && npm ci && npm start
```

Sign in with a token from `var/p12-demo/tokens.json` (admin, coach, student).

## Checks (CI job `web`)

```bash
npm run format:check   # Prettier
npm run test:ci        # Vitest unit/component tests
npm run build:prod     # production build, strict templates
```

## Layout

- `src/app/core/` — API client and wire types, auth (bearer in
  `sessionStorage`), guards, card ids, pure replay projection.
- `src/app/shared/` — SVG card (original artwork), status chip.
- `src/app/pages/` — `login`, `arena`, `tournaments`, `tournament-detail`,
  `replay`, `entrants` (Le mie AI), `dashboard` (Dashboard docente).
- `src/testing/replay-fixture.json` — a replay produced by the API; a Python
  test keeps it identical to the backend contract.
