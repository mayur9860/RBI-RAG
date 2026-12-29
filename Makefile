.PHONY: help install install-ml seed serve test eval eval-fast profile demo status fetch docker clean

PY ?= python
VENV ?= .venv
BIN := $(VENV)/bin

help:
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "};{printf "  \033[36m%-14s\033[0m %s\n",$$1,$$2}'

install: ## create venv and install editable package + dev deps
	$(PY) -m venv $(VENV)
	$(BIN)/pip install -U pip wheel
	$(BIN)/pip install -e ".[dev]"
	cp -n .env.example .env || true

install-ml: ## add neural embeddings + cross-encoder reranker (large download)
	$(BIN)/pip install -e ".[ml]"

seed: ## index the offline RBI sample fixtures
	$(BIN)/python -m clausetrack.ingest.reindex --reset --seed

fetch: ## download real RBI circulars into fixtures/raw (needs network)
	$(BIN)/python -m clausetrack.ingest.rbi_scraper --category master-directions --limit 16 --out fixtures/raw
	$(BIN)/python -m clausetrack.ingest.reindex --path fixtures/raw

serve: ## run the API + chat UI on :8000
	$(BIN)/uvicorn clausetrack.api.server:app --host 0.0.0.0 --port 8000 --reload

test: ## run the test suite
	$(BIN)/python -m pytest

eval: ## run the full benchmark suite (retrieval + chunking + faithfulness)
	$(BIN)/python -m benchmarks.run_suite --k 5

eval-fast: ## retrieval comparison only
	$(BIN)/python -m benchmarks.run_suite --experiment retrieval --k 5

profile: ## run the non-invasive latency/QPS systems profiler
	$(BIN)/python -m benchmarks.profiler --runs 60 --k 5

demo: ## reproduce the live supersession / straddling-chunk demo
	$(BIN)/python scripts/demo_supersession.py

status: ## show what is indexed
	$(BIN)/python -m clausetrack.ingest.reindex --status

docker: ## build and run with docker compose
	docker compose up --build

clean:
	rm -rf data/*.db data/uploads .pytest_cache **/__pycache__
