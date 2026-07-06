# Created by: Mustafa Can Caliskan, Jun 2026
# Description: Convenience targets for the GBAD/IAMD testbed: environment setup,
#              lint/format/test, the Docker-free in-process proof, the full Docker
#              stack lifecycle, and one-shot / campaign fault injection.

.PHONY: help install lint fmt test demo up down logs audit ps stack campaign \
        crash qos-reliability qos-durability clean

# Default DDS isolation domain for local (non-Docker) runs.
DOMAIN ?= 61

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| awk 'BEGIN{FS=":.*?## "}{printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

# --------------------------------------------------------------------------- #
# Local development (uses the uv-managed virtualenv)
# --------------------------------------------------------------------------- #
install: ## Create the venv and install deps + dev tooling
	uv sync --extra dev

lint: ## Lint with ruff (PEP8 + correctness)
	uv run --extra dev ruff check .

fmt: ## Format with black
	uv run --extra dev black .

test: ## Run the test suite (unit + DDS smoke + e2e)
	# `python -m pytest` (not bare `pytest`) so the suite runs under the project
	# venv's interpreter, where cyclonedds is installed — otherwise the DDS smoke
	# and e2e tests silently skip on a mismatched system pytest.
	uv run --extra dev python -m pytest

demo: ## Docker-free proof: inject a QoS fault and watch the loop heal
	DDS_DOMAIN_ID=$(DOMAIN) uv run python -m demo.loop_demo

# --------------------------------------------------------------------------- #
# Docker stack lifecycle
# --------------------------------------------------------------------------- #
up: ## Build and start the full stack (node1-4 + collector + VictoriaMetrics)
	docker compose up --build -d

down: ## Stop the stack and remove volumes
	docker compose down -v

ps: ## Show stack status
	docker compose ps

logs: ## Follow the SHM control-plane (node4) logs
	docker compose logs -f node4

audit: ## Follow the closed-loop audit trail (host-mounted ./logs)
	tail -f logs/audit.jsonl

# --------------------------------------------------------------------------- #
# Fault injection (the stack must be up; targets below ensure it)
# --------------------------------------------------------------------------- #
stack: ## Start the stack (no rebuild) and wait for DDS discovery to settle
	docker compose up -d
	@echo ">> waiting for nodes + SHM to come up and discover each other..."
	@sleep 12

campaign: stack ## Hands-off: inject every scenario and print a pass/fail report
	docker compose run --rm --entrypoint python injector -m faultinjector.campaign

crash: stack ## Class-A: kill the sensor node (node1)
	docker compose run --rm injector --target node1 --fault crash

qos-reliability: stack ## Class-B: reliability QoS mismatch on Track
	docker compose run --rm injector --target node1 --fault qos_reliability --topic Track

qos-durability: stack ## Class-B: durability QoS mismatch on Track
	docker compose run --rm injector --target node1 --fault qos_durability --topic Track

# --------------------------------------------------------------------------- #
clean: ## Remove caches and runtime artifacts
	rm -rf .pytest_cache **/__pycache__ *.egg-info logs audit audit.jsonl
