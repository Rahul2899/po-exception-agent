# Contributing (and how I work on this repo)

Even as a solo project, every change follows the same steps a team would use. It keeps the history readable and makes each change explainable.

## Branches

- `main` is always working: CI green, demo runnable.
- One branch per milestone task: `m2/german-number-normaliser`, `m4/two-pass-extraction`.
- Merge to `main` through a pull request, even when working alone. The PR description is the record of why.

## Commits

[Conventional Commits](https://www.conventionalcommits.org/) style:

```
feat(normalise): parse German thousands separators
fix(match): prefer explicit PO line reference over fuzzy match
test(decide): add tolerance-edge cases for price changes
docs(adr): record choice of OpenRouter
chore(ci): cache uv dependencies
```

- Small commits, one idea each.
- The message says what and why, not "update files".

## Before opening a pull request

1. `make check` passes.
2. You read the whole diff yourself (`git diff main`), line by line.
3. You can answer: what does this change do, why this way, what would break it?
4. `DEVLOG.md` has today's entry.
5. If a prompt changed, `EVAL_LOG.md` has the new dev eval.

## Working with an AI coding agent

- The agent proposes a plan; you approve it before code is written.
- The agent never commits or pushes. You do.
- If you can't explain a line, ask the agent to explain it, then rewrite it in your own words or remove it.
- Keep the agent inside one milestone. Out-of-scope ideas go to `IDEAS.md`.

## Releases

Tag milestones that change behaviour: `v0.2.0` after M3, `v0.5.0` after M7, `v0.8.0` after M9, `v1.0.0` at M11. Update `CHANGELOG.md` with each tag.
