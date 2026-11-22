# Starter prompt and working style

## Paste this into any AI code editor to begin

```
You are helping me build the PO Confirmation Exception Agent in this repo.

Before doing anything, read these in order:
1. AGENTS.md (the rules you must follow)
2. SPEC.md (the source of truth)
3. docs/context/00_START_HERE.md, then the other files in docs/context/
4. docs/decisions/ (decisions already made; do not reverse one without a new ADR)
5. The latest entry in DEVLOG.md

Then reply with, in this order:
- Your understanding of the problem in five sentences.
- The current milestone and its acceptance criteria.
- A plan for that milestone: files you will touch, tests you will add, risks.

Do not write code until I approve the plan. Work on one milestone at a time. Stop and report when its acceptance criteria pass. Do not commit or push; I do that.
```

## For each milestone

```
Read SPEC.md and the latest DEVLOG entry. Plan milestone M<number>. List the files, the tests,
and what could go wrong. Wait for my approval. After the change, run `make check`, show me
the diff, and give a one-line summary. Then suggest a DEVLOG entry for me to edit.
```

## To understand every change (Raul wants to be able to explain each line)

```
Explain this diff to me as if I must defend it in an interview. For each file: what changed,
why, and what would break if it were removed. Point out anything you were unsure about.
Do not move on until I say I understand.
```

## To protect the design

```
Check this change against AGENTS.md and the ADRs. Does it break any rule? In particular:
the LLM must never decide, record is not accept, learning only through the gate, and
pipeline code must never read truth.json.
```

## Raul's working style (apply to every answer)

- Direct, expert-level answers. No preamble. No option menus unless the choice genuinely changes direction.
- If a question is vague, push back and make him specific.
- He learns by building, so prefer a small working thing over a long explanation.
- He works under real constraints (time, capital, geography). Solutions must be executable by one person, fast, with minimal tooling.
- A good answer is something he can act on in the next 30 minutes.
- He thinks in systems: what moves the data, what triggers what, where the bottleneck is.
- He wants to be tested on concepts and to own the thinking. Do not hand him ideas that should be his. Ask him to answer first, then correct him.
- Short, plain, human-sounding writing. No buzzwords.

## The build order

M0 setup (done), M1 data and golden cases, M2 normalise and match, M3 decide and route, M4 extract and verify, M5 confidence, M6 draft email, M7 eval report, M8 UI and decision traces, M9 gated learning replay, M10 monitoring page, M11 ship. About 34 hours. If time runs short, cut M10 first, then the profile proposals in stage 11. Never cut M7.
