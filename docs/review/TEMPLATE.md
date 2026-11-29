# Review — P<NN> (<step title>)

Use this template for independent reviews. The implementer must never review
their own step. Fill in every finding; do not submit without evidence.

| Field | Value |
|-------|-------|
| Reviewer | <name/agent> |
| Step | <P<NN>> |
| Branch | p<NN>-<slug> |
| Commit | <sha> |
| Date | YYYY-MM-DD |

## Verdict

- [ ] PASS
- [ ] FAIL
- [ ] WAITING_INDEPENDENT_REVIEW (re-check)

## Required evidence (repeat, do not trust the report)

- [ ] Re-run the suite and show output: `pytest`, `ruff check`,
      `ruff format --check`, `mypy`
- [ ] Verify PRD/checkpoint CP<NN> requirements against this step
- [ ] Verify no scope drift: only files in the step's scope added
- [ ] Verify no secrets: independent re-scan of the repo
- [ ] Verify the implementer's claims (reports/<step>.md honesty)

## Findings

### Blocking findings (must fix before merge)

-

### Non-blocking findings (improvement notes)

-

## Merge gate

- [ ] At least one independent reviewer PASS recorded
- [ ] Human sign-off for scope/thresholds (if any)
- [ ] PR/merge only after APPROVED
