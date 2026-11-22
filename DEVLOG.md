# Dev log

One entry per working day, newest first. Write it yourself, in your own words, before you stop for the day. This is how you keep track of what the code does when an agent writes much of it, and it's your interview prep.

## Template

```
## YYYY-MM-DD: <milestone>

**Changed:** what changed in the code (files, functions), in two to four lines.
**Why:** the reason, linked to SPEC.md or an ADR.
**How it works:** one paragraph explaining the new code as if to a colleague.
**Checked by:** tests added, eval run, manual check.
**Learned:** one thing you didn't know this morning.
**Not sure yet:** anything you can't fully explain. Resolve before the next milestone.
**Next:** the first task for tomorrow.
```

---

## 2026-11-21: M0 setup

**Changed:** created the repo skeleton: SPEC, AGENTS/CLAUDE rules, docs, ADRs, CI, tooling config.
**Why:** decide scope, stack and rules before writing feature code, so the agent works inside clear limits.
**How it works:** no feature code yet. `make check` runs ruff, mypy and pytest on a smoke test.
**Checked by:** _fill in after the first `make check` and the first green CI run._
**Learned:** _fill in._
**Not sure yet:** _fill in._
**Next:** M1, write master data and the first five golden cases by hand.
