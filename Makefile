.PHONY: fixtures setup lint format typecheck test check data eval replay health export serve api app web-install web-dev web-build demo clean
fixtures:       ## Restore versioned synthetic fixtures
	@test -d data/cases/demo && test -d data/cases/dev && test -f data/pos/4500000001.json || tar -xzf data/fixtures.tar.gz -C data
setup: fixtures ## Install Python and web dependencies
	uv sync
	cd web && pnpm install
lint:
	uv run ruff check src tests
format:
	uv run ruff format src tests
	uv run ruff check --fix src tests
typecheck:
	uv run mypy src
test: fixtures           ## Unit and regression tests (no network)
	uv run pytest -m "not llm"
check: lint typecheck test
data:           ## Generate dev/test streams and demo cases (fixed seeds)
	uv run poagent synth
eval: fixtures           ## make eval SPLIT=dev
	uv run poagent eval --split $(or $(SPLIT),dev)
replay: fixtures         ## Learning replay on a split
	uv run poagent replay --split $(or $(SPLIT),dev)
health: fixtures
	uv run poagent health --split $(or $(SPLIT),dev)
export: fixtures         ## Precompute everything the web app shows into web/public/demo
	uv run poagent export
api: fixtures            ## The agent and API on http://127.0.0.1:8000 with the live feed (SQLite in var/; seeds a fresh store)
	uv run poagent serve --port 8000 --feed
serve: api
app: fixtures            ## API plus the built web app on http://127.0.0.1:4173 (Ctrl-C stops both)
	cd web && PLUMBLINE_API=http://127.0.0.1:8000 pnpm build
	uv run poagent serve --port 8000 --feed & api=$$!; trap 'kill $$api' EXIT INT TERM; cd web && PLUMBLINE_API=http://127.0.0.1:8000 pnpm preview
web-install:
	cd web && pnpm install
web-dev:        ## Frontend on http://127.0.0.1:5173
	cd web && PLUMBLINE_API=http://127.0.0.1:8000 pnpm dev
web-build:
	cd web && pnpm build
demo:           ## Everything local: export, then serve the built site
	$(MAKE) export && cd web && pnpm build && pnpm preview
clean:
	rm -rf .pytest_cache .mypy_cache .ruff_cache web/dist
