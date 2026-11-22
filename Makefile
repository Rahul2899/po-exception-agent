.PHONY: setup lint format typecheck test check eval app data clean

SPLIT ?= dev

setup:          ## Install dependencies and git hooks
	uv sync
	uv run pre-commit install

lint:           ## Check style and common bugs
	uv run ruff check src tests

format:         ## Auto-format code
	uv run ruff format src tests
	uv run ruff check --fix src tests

typecheck:      ## Static type checks
	uv run mypy src

test:           ## Unit and regression tests (no network)
	uv run pytest -m "not llm"

check: lint typecheck test   ## Everything CI runs

data:           ## Generate synthetic data (fixed seed)
	uv run poagent synth --seed 42

eval:           ## Run evaluation: make eval SPLIT=dev
	uv run poagent eval --split $(SPLIT)

app:            ## Start the review UI
	uv run streamlit run app/streamlit_app.py

clean:          ## Remove caches (keeps LLM response cache)
	rm -rf .pytest_cache .mypy_cache .ruff_cache
