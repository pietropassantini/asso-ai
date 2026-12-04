# P12 independent review — FAIL

Reviewed `72fd96fabcc7495b174f68ccd5c010f95ed13231` on 2026-12-03. Implementation `527b570`, base `224d01d`. P11 is DONE and ADR-0013 is Accepted in the base. ADR-0014 remains Proposed.

## Blocking — late responses render the wrong replay

`web/src/app/pages/replay/replay.ts:105–109,126–152` starts three independent subscriptions on each route change. Resetting the table does not cancel the old requests or bind their responses to the active tournament and play. The tournament detail component uses the same unguarded pattern for leaderboard, results and play lists.

I added a temporary Angular test using the real component and HTTP test controller. I started a request for a completed replay, switched the same component to a running tournament, delivered its 409 responses and finally delivered the earlier successful replay. The API rejection alert stayed visible but the table displayed **40 card components from the old replay** under the current route. The regression test expected zero. This demonstrates stale client state. The API correctly denied the active tournament and the test did not disclose its actual cards.

Scope every result to the active route and cancel reads when its identifiers change or the component is destroyed. Clear the associated view, metadata and paging state together. Add a regression for response reordering after navigation to a refused tournament and between two valid plays. Apply the same discipline to published data in the tournament detail.

## Replay consistency hardening

`src/asso/arena/replay.py:128–132` validates published points only if a non-forfeited replay reaches a terminal hand. A stored non-forfeit play with an incomplete but internally hash-consistent log is returned with its published points and a null score. With a disposable copy of the submitted test report, I kept one legal move and recomputed that log's hash. The endpoint builder returned two frames and published points 3–1 with no computed score and a turn still active. The normal P10 writer validates its reports, so this is a defensive gap for inconsistent persisted data rather than evidence of a faulty normal P10 run. Require a terminal state for non-forfeits and check the recorded final digest and points consistently with P10. Cover incomplete non-forfeits and preserve legitimate forfeits.

## Independent checks

- Local Linux, CPython 3.12 and Node 24.22.3. Ran `npm ci`, Prettier, the submitted Angular suite (**29 passed**) and production build. Initial bundle 310.71 kB raw. The additional temporary regression failed with 40 cards instead of zero and was removed from the review checkout.
- Arena suite **126 passed, 2 skipped, 16 deselected**, including replay and principal endpoints. Ruff lint and format, strict mypy and Git whitespace checks passed.
- [Exact-commit CI](https://github.com/pietropassantini/asso-ai/actions/runs/47062255383). The UI, PostgreSQL integration, secret scan, dependency inventory and Python 3.14 jobs were green when checked. Python 3.12 was still running at that check. The focused Angular reproduction used the HTTP test controller. I did not repeat the manual browser and viewport walkthrough reported by the implementer.

CP12 remains in independent review. Recheck replay isolation across navigations and result integrity before approving the step and the ADR.


## Independent recheck — PASS

Reviewed `9be4813ebeecb90bc8fb4641b5b527a0c98eb4b9` on 2026-12-03, including remediation `5dd44c7`. Both findings above are closed.

- Replay requests are scoped to the current tournament and play. The Angular tests verify cancellation when switching to a running tournament with a 409 response, when switching between valid plays, and when destroying the component. The running-tournament view has zero card components. Tournament detail tests verify cancellation of old published data and superseded play pages.
- A non-forfeited replay now requires a terminal hand, the recorded final digest and matching points. Regression tests reject an incomplete log with a valid recomputed hash, a wrong final digest and wrong or missing points. A legitimate technical forfeit remains replayable without a final score.
- Local Angular suite **38 passed**. Prettier and production build passed. Local Arena suite **129 passed, 2 skipped, 16 deselected**. Ruff lint and format, mypy and Git whitespace checks passed.
- [CI for the reviewed commit](https://github.com/pietropassantini/asso-ai/actions/runs/47066081534) passed all six jobs, including Angular and PostgreSQL integration. The recheck used Angular component and HTTP tests and did not repeat the manual browser and viewport walkthrough.

The independent review gate is satisfied. Human sign-off on ADR-0014 is pending before P12 can advance.
