.PHONY: help venv install migrate seed run-dev test eval eval-retrieval benchmark lint security-scan up down clean

PYTHON := .venv/bin/python
PYTEST := .venv/bin/pytest
RUFF := .venv/bin/ruff
ALEMBIC := .venv/bin/alembic
UVICORN := .venv/bin/uvicorn

help:
	@echo "OpsPilot AI — Available Targets:"
	@echo "  make install        Create .venv and install backend + dev dependencies"
	@echo "  make migrate        Run Alembic database migrations to head"
	@echo "  make seed           Seed roles, sample service topology, and bootstrap admin (from env)"
	@echo "  make run-dev        Run FastAPI locally with reload (SQLite or Postgres via DATABASE_URL)"
	@echo "  make test           Run unit, integration, security, e2e, and evaluation tests"
	@echo "  make eval           Run 110-scenario agent benchmark + 4-way ONNX retrieval ablation"
	@echo "  make eval-retrieval Run 4-way ONNX retrieval ablation only"
	@echo "  make benchmark      Run concurrent API load benchmark + ONNX reranker pool optimization"
	@echo "  make lint           Run ruff static checks"
	@echo "  make security-scan  Run bandit static security analysis"
	@echo "  make up             Start full local Docker Compose stack"
	@echo "  make down           Stop Docker Compose stack"

install:
	uv venv .venv --python 3.12
	uv pip install --python .venv/bin/python -e ".[dev]"

migrate:
	$(ALEMBIC) upgrade head

seed:
	$(PYTHON) -m backend.database.seed

run-dev:
	$(UVICORN) backend.main:app --host 0.0.0.0 --port 8000 --reload

test:
	$(PYTEST) tests/unit tests/integration tests/security tests/e2e tests/evaluation

eval:
	$(PYTHON) -m backend.evaluation.agent_benchmark
	$(PYTHON) -m backend.evaluation.retrieval_benchmark

eval-retrieval:
	$(PYTHON) -m backend.evaluation.retrieval_benchmark

benchmark:
	$(PYTHON) -m backend.evaluation.load_benchmark

lint:
	$(RUFF) check backend simulator tests

security-scan:
	.venv/bin/bandit -r backend simulator -ll

up:
	docker compose up --build -d

down:
	docker compose down

clean:
	rm -rf .pytest_cache .ruff_cache htmlcov .coverage opspilot_dev.db
