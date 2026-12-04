# ADR-0014 — Arena UI (P12) and its API contract

Status: Accepted (human sign-off 2026-12-04, after independent recheck PASS on `9be4813`)
Date: 2026-12-03

## Context

P12 delivers the Angular UI for enrollment, upload, replay, leaderboards,
results and the teacher dashboard (PRD §4 P12). CP12 requires learner and
teacher E2E flows, basic accessibility, **no hand revealed during an active
match**, and results consistent with the backend.

The P11 API (ADR-0013) had no way to (a) tell the UI who the bearer is and
(b) show how a hand was played. ADR-0013 also left the UI access flow "to be
confirmed before P12 integration". `web/README.md` (P00) mentioned Angular 18
and Sirio WebKit as placeholders.

## Decision

1. **Three read-only endpoints** (all roles, edition-scoped like the rest of
   the API, P06/P11 error envelope):
   - `GET /api/v1/me` — `{id, label, role, edition_id}` of the bearer; never
     the token.
   - `GET /api/v1/tournaments/{id}/plays` — paginated play summaries (seats,
     points, forfeit), **no** action logs.
   - `GET /api/v1/tournaments/{id}/plays/{index}` — frame-by-frame replay
     rebuilt by the engine (`rotated_deal` + `replay`), with the final hand
     score checked against the published points.

   Replays are served **only** when the tournament is `completed` (409
   `replay_unavailable` otherwise), **only** for the `development`
   namespace (holdout seeds stay reserved: the key never reaches the API),
   only when the report carries logs, and only when each log matches its
   `log_sha256`. Nothing is read from running jobs, so no hand can leak
   while a match is in progress. Out of range → 404 `play_not_found`.
2. **Access flow**: the UI keeps the provisioned opaque bearer credential of
   ADR-0013, verified with `GET /me` before it is kept, in
   `sessionStorage` (one tab, cleared on close) — never in `localStorage`,
   cookies or URLs. The interceptor attaches it only to same-origin
   `/api/v1/…` requests and ends the session on 401. No password/JWT flow is
   introduced. The API is consumed same-origin (dev: Angular proxy; deploy:
   reverse proxy in P13), so no CORS is opened.
3. **Stack**: Angular 22.3 (current stable; 18 is out of support) with
   standalone components, signals, strict templates, Vitest; exact pins and
   `package-lock.json`. No Sirio WebKit: it is a third-party (INPS) design
   system unrelated to this project; the UI uses its own original theme and
   SVG card artwork (PRD §7, licences).
4. **Table view is a replay viewer.** The concept image shows a "your turn /
   play card" table; human online play is P1 (PRD §1), so P12 renders the
   same table for completed plays, with transport controls. By default only
   the viewpoint seat's hand is face up; "show all hands" is an explicit
   toggle, available only because the play is finished.

## Alternatives considered

- Replaying client-side from the action log: would duplicate the rules in
  TypeScript and expose seeds/logs wholesale; rejected (engine stays the only
  authority).
- Serving replays of running tournaments with hidden hands: needs live state
  from the runner and a per-seat projection; out of scope and riskier for
  CP12.
- Token in memory only: safest but every reload logs out; `sessionStorage`
  is the agreed compromise (XSS risk mitigated by strict templates, no
  `innerHTML`, no third-party scripts).

## Consequences

- API contract grows by three GET endpoints and two error codes
  (`replay_unavailable` 409, `play_not_found` 404), signed off by a human
  on 2026-12-04.
- Draft tournaments return an empty `roster` until start (P11 behaviour):
  the UI confirms each enrollment but cannot list pending enrollments.
- A coach can only enroll entrants they uploaded (P11 rule); the UI lists all
  active entrants of the edition and surfaces the 404 as an error.
- Deployment (static build behind the same origin as the API, TLS) is P13.
