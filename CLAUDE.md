# CLAUDE.md

Entry point for Claude Code. The shared rules for every coding agent live in AGENTS.md:

@AGENTS.md

## Claude Code specifics

- Start each session by reading `SPEC.md`, `docs/context/00_START_HERE.md` and the latest entry in `DEVLOG.md`.
- Use plan mode for anything touching more than one file.
- Common commands:
  - `make check` runs lint, type checks and tests
  - `make test` runs tests only
  - `make eval SPLIT=dev` runs the evaluation on the dev split
  - `make app` starts the Streamlit review UI
- Permissions are set in `.claude/settings.json`. Do not ask to read `.env` or to run `git push`.
- After finishing a task, suggest a DEVLOG entry (what changed, why) for the human to edit and keep.
