# Top-level convenience targets. Run from repo root.

.PHONY: install dev ingest test eval clean

install:
	cd backend && uv venv --python 3.11 .venv && uv pip install -e .[dev]
	cd frontend && npm install

dev:
	@echo "Run these in two terminals:"
	@echo "  1) APP_ENV=testing uvicorn app.main:app --reload --app-dir backend"
	@echo "  2) cd frontend && npm run dev"

ingest:
	cd backend && APP_ENV=testing .venv/bin/python -m scripts.ingest_all

test:
	cd backend && APP_ENV=testing .venv/bin/pytest -v

eval:
	cd backend && APP_ENV=testing .venv/bin/python -m scripts.eval_rag
	cd backend && APP_ENV=testing .venv/bin/python -m scripts.eval_persona

clean:
	rm -rf data/raw data/chroma data/sqlite data/cache data/traces
	rm -rf backend/.venv backend/.ruff_cache backend/.pytest_cache
	rm -rf frontend/node_modules frontend/.next
