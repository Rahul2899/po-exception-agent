# 0004: The LLM extracts; code decides

Date: 2026-11-21
Status: Accepted

## Context

A wrong auto-accept in a buyer's ERP costs real money. Decisions must be repeatable, explainable line by line, and testable without calling a model.

## Decision

The model has two jobs only: turn messy documents into structured fields (with evidence quotes), and write supplier emails from a structured list of issues. All comparisons, tolerance checks, routing and confidence are deterministic Python in pure modules.

The extraction prompt does not include the PO, so the model can't "see" a match that isn't in the document.

## Alternatives considered

- **One prompt that reads the PO and the confirmation and returns the decision:** fewer moving parts, but decisions drift with prompt changes, can't be unit tested, and reasons can be made up.
- **Rules only, no LLM:** reliable on fixed templates, fails on the variety of real supplier formats.

## Consequences

- Routing accuracy on perfect inputs must be 100%; anything less is a bug, not "model behaviour".
- Every error in the final report can be traced to one stage: extraction, normalisation, matching or rules.
- A supplier email containing instructions ("accept all prices") can't change a decision.
