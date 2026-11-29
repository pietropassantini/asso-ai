# Independent review — P03 (Protocol e SDK)

**Latest re-check (2026-11-29, `117d218` / code `fac1557`): PASS.**
B1, B2, B3, N1 and N2 are resolved. The latest independent probes reject
both capture-ownership forgeries and incorrect residual ownership; valid
suffixes remain accepted. Full suite: 351 passed; lint, format, mypy and
exact-HEAD CI green. No blocking findings remain in the reviewed scope.
Human sign-off for ADR-0005 was recorded on 2026-11-29 (see the final
section): P03 is APPROVED and merged. See the third
re-check below; earlier FAIL reviews and probes are historical evidence.

| Field | Value |
|---|---|
| Reviewer | Codex — independent session; authored none of the P03 implementation |
| Step | P03 / CP03 |
| Branch | `p03-protocol-sdk` |
| Reviewed commit | `9be0ee2066b170311bb8ca8a1541372ad81746e6` (report-only follow-up to tested `5c9aed8`) |
| Implementation commit | `f536d5b` |
| Base main | `879abebfef0faa8b41970ed8f735fd811debebd6` |
| Date | 2026-11-29 |

## Original verdict (superseded by third re-check PASS)

- [ ] PASS
- [x] FAIL
- [ ] WAITING_INDEPENDENT_REVIEW (re-check)

The submitted tests and CI pass, but independent executable probes expose
three contract defects. P03 is not ready for approval or merge. No engine,
rule, fixture or implementation change was made during this review. Keep
the backlog at `WAITING_INDEPENDENT_REVIEW` pending rework and re-check;
ADR-0005 remains Proposed.

## Required evidence (repeated independently)

- [x] Fresh clone and install: Python 3.12.14 on Linux; new `.venv`;
  `python -m pip install -e '.[dev]'` succeeded with the exact pinned
  pytest 9.0.2, ruff 0.15.15 and mypy 2.4.1.
- [x] `.venv/bin/python -m pytest` → **315 passed in 30.55s**.
- [x] `.venv/bin/python -m ruff check .` → **All checks passed!**
- [x] `.venv/bin/python -m ruff format --check .` → **46 files already formatted**.
- [x] `.venv/bin/python -m mypy` → **Success: no issues found in 46 source files**.
- [x] `.venv/bin/python -m pip check` → **No broken requirements found**.
- [x] CI inspected directly through GitHub Actions API:
  [run 46290395640](https://github.com/pietropassantini/asso-ai/actions/runs/46290395640)
  on tested `5c9aed8` and
  [run 46290627295](https://github.com/pietropassantini/asso-ai/actions/runs/46290627295)
  on `9be0ee2066b170311bb8ca8a1541372ad81746e6`, both conclusion `success`.
  Quality Python 3.12, Quality Python 3.14, Secret scan and Dependency
  inventory all succeeded; install/lint/format/mypy/tests/gitleaks/inventory
  steps were individually verified, not inferred from the implementer report.
- [x] PRD §2 / §4 P03, AGENTS.md, accepted ADRs 0001–0004, proposed ADR-0005,
  backlog, step document, report, implementation and relevant tests inspected.
  P02 is APPROVED and merged into the branch base.
- [x] Scope: 22 changed paths in `origin/main...5c9aed8`, confined to
  protocol/SDK, their tests, P03 docs/ADR/report and backlog. No engine,
  runtime, rules or fixture changes; no dependency changes.
- [x] Secrets: independent scan of all 80 tracked files for private-key
  headers, GitHub tokens, AWS access IDs and long literal password/API-key/
  client-secret assignments found no matches. No secret values printed.
  CI gitleaks also succeeded. Pattern scans are evidence, not a proof of absence.
- [x] Report provenance: all **18/18 SHA-256 blob hashes** in
  `reports/P03-protocol-sdk.md` recomputed with `git show f536d5b:<path>`
  and matched. `f536d5b..5c9aed8` changes only BACKLOG.md, ADR-0005,
  step document and report. The suite independently reproduced all six
  pinned digests via their assertions. Runtime differs from the Windows
  report, as expected; no false test-output claim identified.
  During this review the branch advanced to `9be0ee2`: the entire follow-up
  diff was inspected and changes only the report's CI evidence (8 diff
  lines). Implementation and tests are byte-identical, so local test/probe
  evidence remains applicable. The new HEAD's CI was independently checked.
- [x] Additional probes below executed successfully on the unchanged
  submitted implementation. They reproduce failures that the submitted
  315 tests do not cover.

## CP03 assessment

| Requirement | Assessment |
|---|---|
| No hidden-hand/RNG leakage into observations or encoder | Submitted 4,800 hidden-hand redistribution comparisons and negative controls reproduced; inspection confirms the projected fields contain own hand plus public information. No direct hidden-card leak found. |
| Stable canonical actions and encoder | Round-trips and regression digests reproduced; strict canonical action IDs and batch alignment verified. |
| State separated by seat and hand | **Not met: B1.** Non-consecutive object reuse crosses hand boundaries. |
| Protocol / SDK contract tests | **Incomplete: B2/B3.** Legal deterministic memory is rejected by conformance, while impossible public history passes parsing. |
| Layering / scope | Maintained; pure stdlib implementation, no runtime dependency or engine change. |

## Blocking findings (must fix before merge)

### B1 — Agent state survives non-consecutive hands; conformance misses reuse [P1]

Locations: `src/asso/sdk/adapter.py:218–225`,
`src/asso/sdk/conformance.py:56–69`.

`_spawn` compares a returned agent only with agents in the current hand and
`self._previous`, then replaces `_previous`. A factory rotating two pools
of four cached agents is accepted for hands 1, 2 and 3. Hand 3 reuses hand
1's objects, including all accumulated private state. The independent probe
records call counts **[10,10,10,10] → [10,10,10,10] → [20,20,20,20]**.
This violates PRD §2 and ADR-0005's fresh-instance / per-hand separation
contract, without requiring malicious introspection or process access.

The conformance kit creates a new adapter for each seed and repeat. A
factory caching one agent per seat therefore returns **passed=True** over
two different deals (`require_deterministic=False`), with each cached agent
accumulating 20 decisions. Turning off the optional determinism check must
not disable the mandatory lifetime/separation check.

Required correction: reject previously used live agent instances across
the adapter's lifetime, including non-adjacent hands and failed/partial
spawns where applicable; define the identity/lifetime guard explicitly.
Exercise multiple hands through the same guarded lifecycle in conformance.
Use a strategy that does not confuse recycled Python IDs with live-object
reuse or silently permit factory caches.

Acceptance: regression tests for alternating pools over at least three
hands and a cached-per-seat factory in the conformance kit, including
`require_deterministic=False`; fresh factories must continue to pass.

### B2 — Deterministic stateful agents falsely fail conformance [P2]

Location: `src/asso/sdk/conformance.py:79–97`.

`_probe_fresh_agents` constructs a new agent for every decision and compares
its first action with an in-hand agent's later action. Determinism of an
agent with local memory requires identical prior inputs and state, not only
the latest observation. The SDK expressly permits per-decision memory in
the agent instance (`agent.py`), and the PRD requires its isolation rather
than its prohibition.

Independent example: a fresh agent increments a local counter and chooses
`legal_action_ids[counter % len(legal_action_ids)]`. Two complete runs from
the same deal produce identical action traces and legal moves throughout.
Nevertheless `check_agent(..., seeds=[0])` returns **passed=False**, with
**24 fresh-agent failures**. First example: move 5, fresh `AC:AS` versus
in-hand `2B:2C`. This blocks valid stateful agents from the default kit.

Required correction: replay the same ordered observation prefix into fresh
agents per seat before comparing decisions, or expose a separately named,
explicit stateless-only check. JSON round-trip conformance and determinism
must remain usable for legal stateful agents. Preserve detection of actual
illegal actions, nondeterminism (when required) and state sharing.

Acceptance: a deterministic counter/memory agent passes the appropriate
default conformance contract; genuine nondeterminism and illegal agents
still fail. Document the treatment of stochastic agents and optional
stateless checks in ADR-0005.

### B3 — Strict parser accepts impossible complete public history [P2]

Locations: `src/asso/protocol/observation.py:381–396` and `_check_history`.

History checks enforce consecutive move numbers, expected seats, canonical
action syntax, membership in the final public-card set and aggregate scopa
counts. They do not verify chronological card use, legal captures or
agreement of the trace with the advertised table, piles and last capturer.

Independent reproduction from a real completed hand: actual move 1 is
`AB:-`, move 2 is `AD:AB`. Replace only move 1 with `AD:-`, leaving all
other state/history fields intact. `Observation.from_dict` accepts the
message even though the same `AD` was played twice and the claimed capture
of `AB` has no preceding deposit. It also accepts
`last_capturing_team=None` on that completed hand. These are detectable
contradictions using public information alone; no hidden-hand access is
needed. This is not a request to prove reachability of arbitrary P01
snapshot states or to authenticate a message's sender.

Required correction: for complete history, replay the public table/capture
effects from the known empty initial table, validate single use of played
cards and capture legality/scopa, then compare final public fields (with
the documented residual-card collection). For suffix histories, document
the validation boundary and enforce all locally decidable constraints.
Apply equivalent checks in `observe` and received-message parsing; do not
weaken CP03 non-interference by depending on hidden hands.

Acceptance: reject the forged duplicate-play example, illegal captures,
incorrect final public piles/table/last capturer and final-move scopa;
retain valid full histories and explicitly supported suffix snapshots.

## Non-blocking findings

- **N1 — Report CI evidence: resolved during review.** The report at
  `5c9aed8` still said 'branch not pushed'. Follow-up `9be0ee2` correctly
  cites run 46290395640; its claims were verified. Cite the new code SHA/run
  again after reworking the blocking findings.
- **N2 — Rotation-test name overstates its coverage.**
  `test_seat_relative_encoding_is_rotation_invariant` checks only the
  `hand_size:self` slot, not equivalence of all 257 features after a
  consistent seat/dealer/team rotation. Add a real metamorphic rotation
  test before using this as evidence of complete rotation invariance.

## Re-check requirements / merge gate

- [ ] B1, B2 and B3 corrected with positive, negative and regression tests.
- [ ] Full suite, lint, formatting, mypy, independent probes and CI green
  on the reworked commit; evidence report and hashes refreshed.
- [ ] Independent reviewer PASS recorded for that commit.
- [ ] Human sign-off for ADR-0005's protocol/encoder/SDK contracts.
- [ ] Only after those gates: P03 APPROVED, then PR/merge. No merge was
  performed by this review.

## Re-check — rework `9818de7`, submitted HEAD `43159c6` (2026-11-29)

| Field | Value |
|---|---|
| Reviewer | Codex, same independent reviewer; no implementation changes authored |
| Reworked implementation | `9818de76298b766b9620d5c176c764b88c5f36e6` |
| Submitted HEAD | `43159c6b4a121f07a1fa8df7b352aa243642bf68` |
| Verdict | **FAIL — B3 remains partly open** |

### Repeated evidence

- `.venv/bin/python -m pytest` → **340 passed in 34.20s**.
- `.venv/bin/python -m ruff check .` → **All checks passed!**
- `.venv/bin/python -m ruff format --check .` → **46 files already formatted**.
- `.venv/bin/python -m mypy` → **Success: no issues found in 46 source files**.
- Inspected all 13 changed paths since the original review. Engine, rules,
  fixtures and dependencies unchanged; changes stay within P03 scope.
- Recomputed **9/9 changed blob hashes** at `9818de7`, all match the rework
  report. `9818de7..43159c6` changes only backlog, ADR-0005, step doc and
  report, so tests run at submitted HEAD exercise exactly the rework code.
- Independently inspected GitHub Actions API for submitted HEAD:
  [run 46292125379](https://github.com/pietropassantini/asso-ai/actions/runs/46292125379),
  exact SHA `43159c6b4a121f07a1fa8df7b352aa243642bf68`: all four jobs
  (Quality 3.12, Quality 3.14, Secret scan, Dependency inventory) and every
  step succeeded. Also verified rework run 46291864119 has conclusion
  success at `9818de76298b766b9620d5c176c764b88c5f36e6`.

### Findings disposition

| Finding | Independent outcome |
|---|---|
| B1, non-adjacent agent reuse | **Resolved.** Original alternating-pool probe now raises AgentError at hand 3; cached-per-seat conformance probe returns passed=False even with determinism disabled. Weak-reference guard checks identity across the full run, and registers instances before a partial spawn can fail. New lifetime/GC/shared-guard/fresh-factory tests pass. |
| B2, deterministic stateful conformance | **Resolved.** Original counter agent now returns passed=True. Ordered-prefix probes retain per-seat memory; statelessness is a separate opt-in. New stateful/stochastic/stateless tests and prior negative controls pass. |
| B3, impossible history | **Partially resolved.** Original duplicate-play forgery now raises ProtocolError ('history move 2: AD was already played'); full public replay checks legality, piles, table, last capturer and scopa. Completed-hand null last capturer is rejected. Suffix parsing still accepts intrinsically illegal captures and a last-capturer field contradicted by the suffix itself (details below). |
| N1, CI evidence | **Resolved.** Rework report cites verified green CI. |
| N2, encoder rotation coverage | **Resolved.** Actual metamorphic rotation test now compares all 257 features; old test renamed. Reproduced as part of the full suite. |

### Remaining B3 — suffix validation skips facts already known locally [P2, blocking]

Locations: `src/asso/protocol/observation.py`, `_check_history_suffix`.
These are two instances of the original B3 validation gap, not a request
for full reachability verification of arbitrary snapshots.

1. **Illegal capture arithmetic.** For a real completed seed-0 hand, retain
   only its last public move (move 40). Its actual action is `8S:8C`.
   Change that action to `8S:AC` while keeping the view unchanged.
   `Observation.from_dict` accepts the message, despite capture value
   **8 != 1**. The action references known public cards and is canonical,
   but cannot be legal on any possible prior table. Missing earlier moves
   do not prevent checking this arithmetic or the equal-value priority
   among the cards explicitly claimed as captured.
2. **Wrong last capturing team after a final deposit.** For a real seed-2
   hand, retain moves 39 and 40: pos3 plays `10S:10D`, then pos4 deposits
   `10B:-`. Change `last_capturing_team` from `team_a` to `team_b`.
   Parsing accepts it. The suffix itself proves the last capture belongs
   to team A; the final deposit cannot change that. The current guard checks
   only whether the *last move* is a capture, instead of using the latest
   capture anywhere in the supplied suffix.

Required correction: validate capture arithmetic/intrinsic legality for
every suffix entry and derive the last capturer from the latest capture
in the suffix whenever one exists. Add regression negatives for both
examples and positive controls for valid suffixes ending in a deposit.
These checks require public data only and preserve non-interference.
Do not resolve this by weakening the documented validation boundary:
original B3 explicitly required all locally decidable constraints.

### Independent reproduction of remaining B3

Run at submitted HEAD; both invalid messages are currently accepted:

```bash
.venv/bin/python - <<'PY'
import random
from asso.engine import deal_hand
from asso.protocol import Observation, observe
from asso.sdk import Agent, MultiAgentAdapter

class First(Agent):
    def act(self, obs):
        return obs.legal_action_ids[0]

def record(seed):
    return MultiAgentAdapter.clone(lambda c: First()).play_hand(
        deal_hand(random.Random(seed)))

r = record(0)
m = observe(r.final_state, 1, r.history[-1:]).to_dict()
assert m['hand']['history'][0]['action'] == '8S:8C'
m['hand']['history'][0]['action'] = '8S:AC'
assert Observation.from_dict(m).history[0].action_id == '8S:AC'
print('BUG: accepted move 40, 8S captures AC (8 != 1)')

r = record(2)
m = observe(r.final_state, 1, r.history[-2:]).to_dict()
assert [(e['position'], e['action']) for e in m['hand']['history']] == [
    (3, '10S:10D'), (4, '10B:-')]
assert m['hand']['last_capturing_team'] == 'team_a'
m['hand']['last_capturing_team'] = 'team_b'
assert Observation.from_dict(m).last_capturing_team == 'team_b'
print('BUG: accepted last capturer B despite last capture by pos3 / team A')
PY
```

P03 remains **WAITING_INDEPENDENT_REVIEW**, ADR-0005 remains Proposed.
No implementation change, approval or merge performed. Next re-check must
close the remaining B3 cases and repeat the relevant checks on the new SHA.

## Second re-check — rework `f3e31b3`, HEAD `bb97673` (2026-11-29)

| Field | Value |
|---|---|
| Reviewer | Codex, independent reviewer; no implementation changes authored |
| Implementation | `f3e31b323abb8d89f443885086e143df4503e764` |
| Submitted HEAD | `bb97673c9d78bc5fd74064a38365cf8e8328e02f` |
| Verdict | **FAIL — remaining B3 suffix/pile consistency** |

### Verification

The exact previous seed-0 arithmetic forgery (`8S:AC`) now raises
`ProtocolError: history move 40: 8S:AC captures value 1, not 8`.
The exact seed-2 last-capturer forgery now raises
`ProtocolError: last_capturing_team must be the team of the latest capture`.
Untouched observations are accepted as positive controls. Those fixes are
correct; B1/B2's fixes are unchanged, and their regression tests remain in
the full suite. The new validation of known table cards and exact table
state after a scopa was inspected, as were all six changed paths.

Local checks repeated on submitted HEAD (Python 3.12.14, pinned tools):

| Command | Result |
|---|---|
| `.venv/bin/python -m pytest` | **347 passed in 34.92s** |
| `.venv/bin/python -m ruff check .` | All checks passed! |
| `.venv/bin/python -m ruff format --check .` | 46 files already formatted |
| `.venv/bin/python -m mypy` | Success: no issues found in 46 source files |

The two second-rework SHA-256 hashes (observation.py and its test file) were
independently recomputed at `f3e31b3`, **2/2 match**. Follow-up commits to
`bb97673` change only backlog, ADR-0005, step doc and report; engine, rules,
fixtures and dependencies remain unchanged.

CI independently checked through GitHub Actions API:
[run 46293683575](https://github.com/pietropassantini/asso-ai/actions/runs/46293683575)
at exact submitted HEAD `bb97673c9d78bc5fd74064a38365cf8e8328e02f` is
**success**. Quality Python 3.12, Quality Python 3.14, Secret scan and
Dependency inventory, including all their steps, succeeded. The earlier
failed run at `f3e31b3` does not substitute for this newer green evidence.

### B3 remaining case — suffix capture ownership is not checked [P2, blocking]

Location: `src/asso/protocol/observation.py`, `_check_history_suffix`.
The function records the suffix's captured cards in a temporary set, but
never checks their presence in the advertised capturing team's pile.
`validate_observation` only enforces total card count and uniqueness across
the piles, so moving a known captured card to the other team still passes.

Reproduction: seed 0 with the first-legal agent, completed hand, suffix
containing only move 40. Pos4 / team B plays the valid action **`8S:8C`**.
Move **`8S` from team B's captured pile to team A's pile**, leaving every
other field, the legal history and `last_capturing_team=team_b` unchanged.
`Observation.from_dict` accepts the message.

The suffix proves that both `8S` and `8C` belong to team B's pile, regardless
of all preceding play. Capture ownership never transfers after a capture.
This is an observable contradiction, not an unprovable reachability issue.
It matters because captured piles determine points and enter the canonical
encoder; accepted wire data can thus disagree with its own public trace.
The original B3 already required consistency of history with public piles
and locally decidable suffix constraints; this check is still missing.

Required correction / finite acceptance checklist:

- For every capture in the supplied suffix, require the played card and
  every captured card to be in that move's team's advertised captured pile.
- For a completed hand, require any cards known to remain on the table
  after the suffix's last move to belong to the recorded last capturing
  team's pile (residual collection), where those cards are locally known.
- Add independent negatives moving the played card or one captured card
  to the wrong team while preserving total count, uniqueness, canonical
  order and last-capturer field; include a positive unchanged suffix.
- Preserve the supported arbitrary mid-hand snapshot boundary: do not
  require unseen earlier history or hidden hands. Repeat suite and CI,
  retain prior B1/B2/B3 regressions and refresh the report.

### Reproduction

Run at `bb97673`; the final assertion currently succeeds on invalid data:

```bash
.venv/bin/python - <<'PY'
import random
from asso.engine import Card, deal_hand
from asso.protocol import Observation, observe
from asso.sdk import Agent, MultiAgentAdapter

class First(Agent):
    def act(self, obs):
        return obs.legal_action_ids[0]

r = MultiAgentAdapter.clone(lambda c: First()).play_hand(deal_hand(random.Random(0)))
m = observe(r.final_state, 1, r.history[-1:]).to_dict()
assert [(e['position'], e['action']) for e in m['hand']['history']] == [(4, '8S:8C')]
assert Observation.from_dict(m).to_dict() == m  # positive control
m['hand']['captured']['team_b'].remove('8S')
m['hand']['captured']['team_a'].append('8S')
m['hand']['captured']['team_a'].sort(key=lambda c: Card.from_id(c).sort_key)
parsed = Observation.from_dict(m)
assert '8S' in parsed.to_dict()['hand']['captured']['team_a']
print('BUG: accepted 8S in A pile despite suffix proving capture by pos4 / B')
PY
```

No implementation change, approval or merge performed. P03 remains
WAITING_INDEPENDENT_REVIEW and ADR-0005 remains Proposed.

## Third re-check — rework `fac1557`, HEAD `117d218` (2026-11-29)

| Field | Value |
|---|---|
| Reviewer | Codex, independent reviewer; authored none of the implementation |
| Implementation | `fac1557abde899d2f37ed2da9b88e0a8091173e2` |
| Submitted HEAD | `117d2183dc9d780b79dfd0b85e41823c25369237` |
| Verdict | **PASS** |

- [x] PASS
- [ ] FAIL
- [ ] WAITING_INDEPENDENT_REVIEW (re-check)

### Evidence repeated independently

| Command / verification | Result |
|---|---|
| `.venv/bin/python -m pytest` | **351 passed in 35.25s** |
| `.venv/bin/python -m ruff check .` | All checks passed! |
| `.venv/bin/python -m ruff format --check .` | 46 files already formatted |
| `.venv/bin/python -m mypy` | Success: no issues found in 46 source files |
| `.venv/bin/python -m pip check` | No broken requirements found |
| `git diff --check 8c4345f..117d218` | Clean |
| Third-rework SHA-256 blob hashes at `fac1557` | **2/2 match** report |
| Full diff inspection since previous review | Six paths: observation validator/tests plus P03 backlog/ADR/step/report. No engine, rules, fixture or dependency change. |

The entire implementation diff `8c4345f..fac1557` is confined to
`src/asso/protocol/observation.py` and
`tests/test_protocol_observation.py`. The commits from `fac1557` to
`117d218` change only documentation/evidence. Tests were run at the exact
submitted HEAD using Python 3.12.14 and the existing pinned dev tools.
The full suite reproduces the earlier non-interference, action, encoder
and replay digests and retains all B1/B2 and previous B3 regressions.

CI verified directly with GitHub Actions API:
[run 46296108255](https://github.com/pietropassantini/asso-ai/actions/runs/46296108255)
at exact SHA `117d2183dc9d780b79dfd0b85e41823c25369237`, conclusion
**success**. Secret scan, Dependency inventory, Quality Python 3.12 and
Quality Python 3.14 all succeeded, with every job step checked (none failed
or skipped). Report-cited runs 46295606079 at `fac1557` and 46295904475
at `123e03f` were also independently verified as success.

### Independent probe outcomes

Ran a separate script against the unchanged submitted code, without using
the new test helpers. For each case the untouched suffix first round-trips
exactly, then a single card is moved between canonical piles, preserving
uniqueness and total card count:

| Case | Outcome |
|---|---|
| Seed 0; suffix move 40, pos4 `8S:8C`; played `8S` moved B → A | **Rejected:** capture must place played/captured cards in team B's pile |
| Same suffix; captured `8C` moved B → A | **Rejected:** same ownership guard |
| Seed 2; suffix pos3 `10S:10D`, pos4 `10B:-`; residual `10B` moved A → B | **Rejected:** residual must be in last capturing team's pile |
| Original valid suffixes for all three probes | **Accepted**, exact round-trip |

All three independent negatives and their positive controls passed.
The four new in-repo regression tests also pass, including mid-hand
ownership tampering; earlier valid-suffix sweeps still pass.

### Findings disposition

| Finding | Final disposition |
|---|---|
| B1 — state survives non-adjacent hands | **Resolved**, lifetime guard and conformance regressions retained |
| B2 — legal deterministic memory rejected | **Resolved**, ordered-prefix conformance and opt-in stateless probe retained |
| B3 — inconsistent public history | **Resolved for the reviewed acceptance cases:** complete public replay, suffix intrinsic legality/latest capture, capture ownership and locally known final residual ownership enforced |
| N1 — CI evidence | **Resolved**, exact code/documentation CI recorded and checked |
| N2 — rotation coverage | **Resolved**, full-feature metamorphic test retained |

The ownership fix checks the played card and every card of each suffix
capture against the capturing team's public pile. The final residual check
checks known remaining deposited cards against the last capturer's pile.
Both operate on public data only and do not require unseen prior history,
hidden hands or a change to the supported snapshot boundary.

No new blocking finding identified in this re-check. This is implementation
review evidence, not a formal proof of all reachable states, message
authentication or process sandboxing. Arbitrary snapshot reachability and
worker isolation remain outside P03 as documented in ADR-0005.

### Current merge gate

- [x] Independent review **PASS** at `117d218` / implementation `fac1557`.
- [ ] Human sign-off on ADR-0005's protocol, encoder and SDK contracts.
- [ ] P03 APPROVED only after the contract sign-off is recorded.
- [ ] PR/merge only after APPROVED.

This review records technical PASS only. No implementation change, human
sign-off, ADR acceptance, backlog approval or merge was performed. Earlier
FAIL evidence is retained below/in prior sections and in Git history.

---

## Human sign-off and merge record (2026-11-29) — governance record, not a reviewer verdict

- **Human sign-off:** the repository owner approved P03
  ("review pass e ADR-005 approvato"), accepting ADR-0005's protocol
  (`asso-protocol-0.1.0`), canonical encoder (`asso-canonical@0.1.0`) and
  SDK contracts, including the review reworks `9818de7`, `f3e31b3` and
  `fac1557`. This closes the human gate left open by the third re-check
  above (technical PASS).
- **Status:** BACKLOG P03 → **APPROVED**; ADR-0005 → **Accepted**;
  `docs/steps/P03-protocol-sdk.md` → APPROVED.
- **Merge:** `p03-protocol-sdk` → `main` (no force, history preserved).
- The implementer did not modify the reviewer verdict or findings above; the
  reviewer's third re-check PASS is the technical gate, and this record only
  documents the human approval actually given. Any future change to these
  contracts requires a new ADR and human sign-off.

## Original reproducible independent probes

Run from the repository root using its installed Python environment. The
assertions below intentionally confirm the defects in **5c9aed8**; they
should stop passing once the corresponding defects are fixed. They do not
replace the regression tests required above.

```bash
.venv/bin/python - <<'PY'
"""Independent reviewer probes for P03 @ 5c9aed8 (no implementation changes)."""
import json
import random
from dataclasses import replace

from asso.engine import deal_hand
from asso.protocol import Observation, observe
from asso.sdk import Agent, MultiAgentAdapter, check_agent


class First(Agent):
    def __init__(self):
        self.calls = 0

    def act(self, observation):
        self.calls += 1
        return observation.legal_action_ids[0]


class Counter(Agent):
    """Legal, deterministic, per-hand local state as supported by Agent."""
    def __init__(self):
        self.calls = 0

    def act(self, observation):
        index = self.calls % len(observation.legal_action_ids)
        self.calls += 1
        return observation.legal_action_ids[index]


def alternating_reuse():
    pools = [[First() for _ in range(4)] for _ in range(2)]
    def factory(context):
        return pools[(context.hand_number - 1) % 2][context.seat - 1]
    adapter = MultiAgentAdapter.clone(factory)
    counts = []
    for hand in range(1, 4):
        adapter.play_hand(deal_hand(random.Random(hand), hand_number=hand))
        counts.append([a.calls for a in pools[(hand - 1) % 2]])
    assert counts == [[10] * 4, [10] * 4, [20] * 4], counts
    return counts


def cached_conformance():
    cache = {}
    def factory(context):
        if context.seat not in cache:
            cache[context.seat] = First()
        return cache[context.seat]
    report = check_agent(factory, seeds=[0, 1], require_deterministic=False)
    assert report.passed, report
    assert [a.calls for a in cache.values()] == [20] * 4
    return {"passed": report.passed, "hands": report.hands_played,
            "calls": [a.calls for a in cache.values()]}


def deterministic_memory():
    factory = lambda _c: Counter()
    state = deal_hand(random.Random(0))
    first = MultiAgentAdapter.clone(factory).play_hand(state)
    again = MultiAgentAdapter.clone(factory).play_hand(state)
    assert first.action_ids == again.action_ids
    report = check_agent(factory, seeds=[0])
    assert not report.passed
    assert all("fresh agent" in failure for failure in report.failures)
    return {"identical_repeated_trace": True, "passed": report.passed,
            "failure_count": len(report.failures), "first_failure": report.failures[0]}


def forged_history():
    record = MultiAgentAdapter.clone(lambda _c: First()).play_hand(deal_hand(random.Random(0)))
    message = observe(record.final_state, 1, record.history).to_dict()
    history = message["hand"]["history"]
    original = history[0]["action"]
    # First play falsely repeats the card played on move 2: legal syntax,
    # impossible chronology. A complete hand cannot play the same card twice.
    history[0]["action"] = history[1]["action"].split(":")[0] + ":-"
    assert history[0]["action"] != original
    parsed = Observation.from_dict(message)
    assert parsed.history[0].action.card == parsed.history[1].action.card
    no_last = replace(parsed, last_capturing_team=None).to_dict()
    assert Observation.from_dict(no_last).last_capturing_team is None
    return {"original_move1": original, "forged_move1": history[0]["action"],
            "move2": history[1]["action"], "forged_full_history_accepted": True,
            "completed_hand_with_null_last_capturer_accepted": True}


if __name__ == "__main__":
    print(json.dumps({"alternating_reuse_call_counts": alternating_reuse(),
                      "cached_factory_conformance": cached_conformance(),
                      "deterministic_memory": deterministic_memory(),
                      "forged_history": forged_history()}, indent=2))

PY
```
