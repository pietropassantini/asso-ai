# Review — P02 (Engine)

Independent review per `docs/review/TEMPLATE.md`. Produced by a separate agent
session (Claude Code) that authored none of the implementation commits under
review (`d018486`, `3efb911`, `38150eb` — implementer "pi coding agent").

| Field | Value |
|-------|-------|
| Reviewer | Claude Code — independent review session (distinct from the implementer) |
| Step | P02 |
| Branch | p02-engine |
| Commit | `38150eb` (branch HEAD = `origin/p02-engine`); code commit `d018486` |
| Date | 2026-11-29 |

## Verdict

- [x] PASS — no blocking findings; non-blocking notes N1–N8 below.
- [ ] FAIL
- [ ] WAITING_INDEPENDENT_REVIEW (re-check)

CP02 is met and independently confirmed (gates re-run; an independent oracle
re-implementation of the rules agrees with the engine on 80.000 moves).
**Merge gate is not yet fully open:** ADR-0004 defines the engine state /
action-id contract that P03+ build on, and contracts require human sign-off
(AGENTS.md "Governance"). Status should move to APPROVED only after that
sign-off.

## Required evidence (repeated, not trusted from the report)

| Command | Report claim | Reviewer outcome (Python 3.14.0, `.venv`) |
|---|---|---|
| `.venv/Scripts/python -m pytest` | 210 passed in 61.68s | `210 passed in 77.93s (0:01:17)` — **OK** (run twice, both green) |
| `.venv/Scripts/python -m ruff check .` | All checks passed! | `All checks passed!` — **OK** |
| `.venv/Scripts/python -m ruff format --check .` | 30 files already formatted | `30 files already formatted` — **OK** |
| `.venv/Scripts/python -m mypy` | Success, 30 files | `Success: no issues found in 30 source files` — **OK** |
| SHA-256 of committed blobs | listed | spot-checked `state.py`, `legal.py`, `test_engine_soak.py` via `git show d018486:<path> \| sha256sum` — **match** |
| CI run 46285825245 | success on `3efb911` | GitHub API: `head_branch=p02-engine`, `head_sha=3efb911…`, `conclusion=success` — **OK**. HEAD `38150eb` is docs-only (report/backlog), so the run covers all code. |
| Fixture / soak digests | pinned | pinned in tests that pass — **OK** |

- [x] Re-run suite — 4/4 gates green
- [x] PRD/CP02 verified — met (see below)
- [x] Scope drift — none: `git diff main...HEAD` touches only `src/asso/engine/*`,
      `tests/*` (engine tests + `engine_support.py` + `tests/__init__.py`),
      `docs/ADR/0004`, `docs/steps/P02`, `reports/P02`, `BACKLOG.md`.
      `docs/rules/**`, `docs/PRD.md`, `pyproject.toml`, `AGENTS.md` untouched;
      no commit after `d018486` touches `src/` or `tests/`.
- [x] Secrets — none: added-line grep for key/token/password/private-key
      patterns hits only prose in the report; no `.env`/cred/key file in the diff.
- [x] Report honesty — claims reproduced; limits section is accurate.
- [x] Engine purity — `src/asso/engine` imports only stdlib (`re`, `json`,
      `hashlib`, `dataclasses`, `typing`, `collections`) and its own modules;
      no `random` import, RNG only injected.

## CP02 — independent verification

| Requirement | Reviewer evidence |
|---|---|
| 10.000 random deals, no loss/duplication | soak test re-run green (full `validate_state` after each move, aggregate digest pinned) |
| 40 moves per hand | soak asserts 40; reviewer oracle asserts turn = `(dealer + move − 1) % 4 + 1` on each of 40 moves over 2.000 hands |
| Identical replay | soak + fixture repeat-replay green; digests pinned |
| All fixtures PASS | 9/9 events, final state, 7 hand scores, FIX-002/003 `legal_actions` + `forbidden` (`test_engine_legal.py`). Reviewer added check: every fixture move's declared `move`/`pos` equals the engine event's `move`/`position` — **OK** |

**Independent oracle (reviewer-written, appendix A).** A from-scratch
re-implementation of rules §4–§7 using `itertools.combinations` (no engine
helpers) was run against the engine on 2.000 `random.Random(4242)` hands /
80.000 moves: legal action sets, scopa flags (incl. no scopa on move 40),
residual collection to last capture, final piles, scope counters and hand
points (carte / denari / settebello / primiera with missing suit = 0 / scope)
— **all identical**.

Code reading against `docs/rules/001-scopone-rules.md`: equal-value priority,
mandatory capture, free choice among sums, scopa rule, residuals, §7 table,
§8 closure (strict lead with max ≥ target; tie at/over target → oltranza),
dealer rotation §11.3 and opening seat — all consistent.

## Findings

### Blocking findings (must fix before merge)

- None.

### Non-blocking findings (improvement notes)

- **N1 — `validate_state` accepts inconsistent scope / last-capture fields.**
  `src/asso/engine/state.py` `validate_state`: a fresh deal with
  `scope=(99, 0)`, or with `last_capturing_team="team_b"` and both piles
  empty, passes validation (probe 5). Not a §12 invariant, so ADR-0004's
  "every §12 invariant" claim holds, but `from_dict`/`from_snapshot` promise a
  state the engine "can trust", and P03/P05 will load external states.
  Suggest: piles empty ⇔ `last_capturing_team is None`; the
  `last_capturing_team` pile is non-empty; `sum(scope)` bounded by captures
  made.
- **N2 — `finish_hand` is not idempotent.** Calling it again on
  `outcome.state` adds the hand points a second time (FIX-008:
  `(22,22) → (24,24)`, probe 6); nothing in the returned state marks the hand
  as scored. Risk for P06/P11 orchestration. Suggest a "scored" marker, a
  guard, or an explicit documented contract.
- **N3 — Hand card order leaks into equality and digest.** Rules §3: "le mani
  sono insiemi di carte, non sequenze". Two states with identical hand sets in
  different order are `!=` and have different `state_digest` (probe 7), while
  piles are canonically sorted. Gameplay is unaffected (`legal_actions` sorts).
  Suggest canonicalising hands in `HandState`/`deal_hand` before the digest
  becomes a P05/P10 evidence contract — this re-pins the digests, so decide
  before freezing ADR-0004.
- **N4 — `replay` does not validate `initial_state`.** Docstring/report call
  it a validating replay; it validates actions only and accepts a hand-built
  invalid state (probe 8). Suggest `validate_state(initial_state)` at entry.
- **N5 — `play_hand` runs on a `match_over` state** (probe 9). Low risk;
  `start_next_hand` already guards. Consider a guard for symmetry.
- **N6 — Fixture `moves[].pos` is not asserted by the engine tests.**
  Verified consistent by the reviewer; worth one assertion in
  `tests/test_engine_fixtures.py` (`event.position == move["pos"]`) to protect
  the regression.
- **N7 — Dead check in `play_hand`** (`src/asso/engine/match.py`):
  `if len(actions) > MOVES_PER_HAND` after the loop can never fire (the loop
  ends only when all hands are empty). Remove it or make it an in-loop guard.
- **N8 — Report detail:** CI evidence is on `3efb911`, not branch HEAD
  `38150eb` (docs-only, acceptable). Full suite takes ~78 s on the reviewer
  machine, compatible with "~1 minute".

## Merge gate

- [x] At least one independent reviewer PASS recorded (this review)
- [ ] Human sign-off for ADR-0004 (engine state / action-id contract, status
      "Proposed") — **required before APPROVED / merge**
- [ ] PR/merge only after APPROVED

Recommendation: fix N1, N3 and N4 before merge (cheap; N3 re-pins digests),
or record them as explicit P03 entry tasks in the backlog at sign-off.

## Appendix A — reviewer probe (reproducible)

Save as `probe.py` outside the repo and run from the repo root with
`.venv/Scripts/python <path>/probe.py`. Output on `38150eb`:

```
1 fixture pos/move consistent: OK
2/3 oracle legal+transition+scoring on 2000 hands / 80000 moves: OK
5 GAP accepted: scope=99 at move 1
5 GAP accepted: last_capturing_team set with empty piles
6 finish_hand twice: (22, 22) -> (24, 24)
7 same card sets, reversed hand order: equal= False digest equal= False legal equal= True
8 replay accepts unvalidated initial state (no validate_state call)
9 play_hand on a match_over state allowed: 40 moves
```

```python
"""Independent reviewer probes for P02 (oracle re-implementation + edge cases)."""
import itertools, json, random, sys
from dataclasses import replace
sys.path.insert(0, "src"); sys.path.insert(0, ".")
from asso.engine import *  # noqa
from asso.engine import state as st, match as mt, scoring as sc
from tests.engine_support import fixture_state, fixture_actions, load_fixtures

VAL = {"A":1,**{str(i):i for i in range(2,11)}}
PRIM = {"7":21,"6":18,"A":16,"5":15,"4":14,"3":13,"2":12,"8":10,"9":10,"10":10}

def oracle_caps(table, cid):
    v = VAL[cid[:-1]]
    eq = [t for t in table if VAL[t[:-1]] == v]
    if eq: return {frozenset([t]) for t in eq}
    s = {frozenset(c) for r in range(1, len(table)+1) for c in itertools.combinations(table, r)
         if sum(VAL[x[:-1]] for x in c) == v}
    return s or {frozenset()}

def oracle_score(pa, pb, sa, sb):
    pts=[0,0]
    def maj(a,b):
        if a>b: pts[0]+=1
        elif b>a: pts[1]+=1
    maj(len(pa),len(pb)); maj(sum(c.endswith("D") for c in pa), sum(c.endswith("D") for c in pb))
    pts[0 if "7D" in pa else 1]+=1
    def pr(p): return sum(max([PRIM[c[:-1]] for c in p if c.endswith(s)] or [0]) for s in "BCDS")
    maj(pr(pa),pr(pb)); pts[0]+=sa; pts[1]+=sb
    return pts

# 1. fixture declared pos/move vs engine
for fx in load_fixtures():
    r = replay(fixture_state(fx), fixture_actions(fx))
    for mv, ev in zip(fx["moves"], r.events):
        assert (mv["move"], mv["pos"]) == (ev.move, ev.position), (fx["id"], mv, ev)
print("1 fixture pos/move consistent: OK")

# 2+3. oracle legal + scoring + independent sim (own bookkeeping)
rng = random.Random(4242); n_states = 0
for h in range(2000):
    s = deal_hand(rng, hand_number=h % 8 + 1)
    table=[]; piles={"team_a":[], "team_b":[]}; scope={"team_a":0,"team_b":0}; last=None
    for mvn in range(1, 41):
        pos = s.hand.turn
        assert pos == (st.dealer_for_hand(s.match.hand_number) + mvn - 1) % 4 + 1
        acts = legal_actions(s)
        exp = {(c.id, cap) for c in s.hand.hand_of(pos) for cap in oracle_caps(table, c.id)}
        got = {(a.card.id, frozenset(x.id for x in a.capture)) for a in acts}
        assert got == exp, (table, got ^ exp)
        assert len(acts) == len(got)
        a = acts[rng.randrange(len(acts))]
        team = "team_a" if pos in (1,3) else "team_b"
        caps=[x.id for x in a.capture]
        if caps:
            table=[t for t in table if t not in caps]; piles[team]+= [a.card.id,*caps]; last=team
            if not table and mvn != 40: scope[team]+=1
        else: table.append(a.card.id)
        r = apply_action(s, a); s = r.state; n_states += 1
        assert r.event.scopa == (bool(caps) and not table and mvn != 40)
    if table: piles[last]+=table
    assert sorted(x.id for x in s.hand.pile_of("team_a")) == sorted(piles["team_a"])
    assert s.hand.scope == (scope["team_a"], scope["team_b"])
    hs = score_hand(s)
    assert list(hs.hand_points) == oracle_score(piles["team_a"], piles["team_b"], scope["team_a"], scope["team_b"])
print(f"2/3 oracle legal+transition+scoring on 2000 hands / {n_states} moves: OK")


# 5. validate_state gaps
s0 = deal_hand(random.Random(1))
for label, h in [
    ("scope=99 at move 1", replace(s0.hand, scope=(99,0))),
    ("last_capturing_team set with empty piles", replace(s0.hand, last_capturing_team="team_b")),
]:
    try: validate_state(replace(s0, hand=h)); print("5 GAP accepted:", label)
    except Exception as e: print("5 rejected:", label, type(e).__name__)

# 6. finish_hand idempotence
fh = mt.finish_hand
fx = [f for f in load_fixtures() if f["id"]=="FIX-008"][0]
fin = replay(fixture_state(fx), fixture_actions(fx)).final_state
o1 = fh(fin); o2 = fh(o1.state)
print("6 finish_hand twice:", o1.match.game_points, "->", o2.match.game_points)

# 7. hand-order sensitivity of state equality/digest
h = s0.hand; hands = tuple(tuple(reversed(x)) for x in h.hands)
s_perm = replace(s0, hand=replace(h, hands=hands)); validate_state(s_perm)
print("7 same card sets, reversed hand order: equal=", s_perm == s0, "digest equal=", state_digest(s_perm)==state_digest(s0),
      "legal equal=", legal_actions(s_perm)==legal_actions(s0))

# 8. replay on an unvalidated invalid initial state
bad = replace(s0, hand=replace(h, scope=(5,5)))
try: replay(bad, []); print("8 replay accepts unvalidated initial state (no validate_state call)")
except Exception as e: print("8 replay rejects:", e)

# 9. play_hand on finished match state
try:
    m = MatchState(game_points=(22,10), match_over=True, winner="team_a")
    ph = mt.play_hand(replace(deal_hand(random.Random(3)), match=m), rng=random.Random(3))
    print("9 play_hand on a match_over state allowed:", len(ph.actions), "moves")
except Exception as e: print("9 rejected", e)
```

---

## Implementer rework (2026-11-29) — NOT a reviewer verdict

Implementer: pi coding agent (author of `d018486` / `3efb911` / `38150eb`).
Rework commit: `dba8ee9`; CI run **#46287322750** (success: Quality 3.12,
Quality 3.14, Secret scan, Dependency inventory); suite `217 passed`.
The verdict, the findings and the merge-gate checklist above are left
untouched: only an independent reviewer can re-check and change them.

| Finding | Resolution in `dba8ee9` |
|---|---|
| **N1** | `validate_state` rejects scope points beyond the moves played, `last_capturing_team` with an empty captured pile, and `hand_scored` on a running hand. New negative tests cover all three. |
| **N2** | `MatchState.hand_scored` (optional in §10/snapshot load, emitted in both layouts) marks a scored hand; `finish_hand` raises `EngineError("hand N has already been scored")` on a second call. `deal_hand`/`start_next_hand` start with `hand_scored=False`. Negative test added. |
| **N3** | `HandState` canonicalises every hand by `(capture value, suit)` on construction, so equal card sets are equal states with equal digests (rules §3: hands are sets). New equality/digest test. All fixture and soak digests re-pinned: fixture aggregate `a3f941e3…`, soak `6b81641b…`. Snapshot round-trip is now exact on the canonical form (sorted hands + `hand_scored`). |
| **N4** | `replay` calls `validate_state(initial_state)` before replaying; negative test added. |
| **N5** | `play_hand` raises `EngineError("cannot play a hand: the match is over")`; negative test added. |
| **N6** | `test_engine_fixtures.py` asserts `(event.move, event.position) == (move["move"], move["pos"])` for every move of every fixture. |
| **N7** | Unreachable move-count check removed from `play_hand`. |
| **N8** | CI evidence refreshed on the rework commit (run #46287322750; report updated). |

Requested re-check: repeat the four gates and the appendix probes on
`dba8ee9` (probes 5, 6, 8, 9 should now be rejected; probe 7 should report
`equal=True digest equal=True`). Human sign-off for ADR-0004 remains the open
merge-gate item; the implementer does not self-approve.

---

## Human sign-off and merge record (2026-11-29) — governance record, not a reviewer verdict

- **Human sign-off:** the repository owner approved P02
  ("Ok P02 Approvato"), covering the engine implementation including the
  review rework `dba8ee9`, and accepted ADR-0004 (engine state / action-id
  contract). This closes the human-gate item left open above.
- **Status:** BACKLOG P02 → **APPROVED**; ADR-0004 → **Accepted**;
  `docs/steps/P02-engine.md` → APPROVED.
- **Merge:** `p02-engine` → `main` (no force, history preserved).
- The implementer did not modify the reviewer verdict or findings above; the
  reviewer re-check of `dba8ee9` remains a reviewer activity, and this record
  only documents the human approval actually given.
