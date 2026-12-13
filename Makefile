# Short names for the commands of README.md. Windows: use the commands themselves, or `make` in Git Bash.
PYTHON := $(firstword $(wildcard backend/.venv/bin/python backend/.venv/Scripts/python.exe) python)
VENV_PYTHON = $(abspath $(PYTHON))

.PHONY: help install check lint test e2e eval build up down

help:
	@echo "install  packages for backend, frontend and end-to-end tests"
	@echo "check    is this computer ready?"
	@echo "lint     style and types"
	@echo "test     unit, integration, security and frontend tests (no Ollama needed)"
	@echo "e2e      end-to-end tests in a browser, with stand-ins for the models"
	@echo "eval     evaluation with the real models (takes hours without a graphics card)"
	@echo "up, down start and stop the containers"

install:
	$(VENV_PYTHON) -m pip install -e "backend[dev]"
	cd frontend && npm ci
	cd tests/e2e && npm ci && npx playwright install chromium

check:
	$(VENV_PYTHON) scripts/check_env.py

lint:
	cd backend && $(VENV_PYTHON) -m ruff check . ../tests ../evaluation ../scripts
	cd backend && $(VENV_PYTHON) -m ruff format --check . ../tests ../evaluation ../scripts
	cd backend && $(VENV_PYTHON) -m mypy app
	cd frontend && npm run lint && npm run typecheck

test:
	cd backend && $(VENV_PYTHON) -m pytest
	cd frontend && npm test

e2e:
	cd tests/e2e && npm test

eval:
	cd backend && $(VENV_PYTHON) ../evaluation/run_eval.py --name "$(or $(NAME),Evaluation)"

build:
	docker compose build

up:
	docker compose up --build -d

down:
	docker compose down
