.PHONY: install lint format test eval demo-offline web serve mcp security-check

PYTHON ?= .venv/bin/python
PYTEST ?= .venv/bin/pytest
RUFF ?= .venv/bin/ruff
ADK ?= .venv/bin/adk
UVICORN ?= .venv/bin/uvicorn

install:
	$(PYTHON) -m pip install --upgrade pip
	$(PYTHON) -m pip install -e ".[dev]"

lint:
	$(RUFF) check .
	$(RUFF) format --check .

format:
	$(RUFF) check --fix .
	$(RUFF) format .

test:
	$(PYTEST) -v tests/unit tests/integration

eval:
	$(PYTHON) -m eval.run_eval

demo-offline:
	$(PYTHON) -m travel_concierge.cli --demo-offline --prompt 'Plan a 4-night Kyoto trip for 2 from SFO under $$3,200.'

web:
	$(ADK) web .

serve:
	$(UVICORN) travel_concierge.server:app --host 127.0.0.1 --port 8080 --reload

mcp:
	$(PYTHON) -m travel_concierge.mcp_server.travel_mcp_server

security-check:
	$(PYTHON) scripts/security_check.py
