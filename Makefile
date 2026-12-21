.PHONY: install lint format typecheck test eval-offline eval-live demo-offline run-web run-cli tf-init tf-validate tf-plan deploy-agent-engine

install:
	pip install -e ".[dev]"

lint:
	ruff check sustainability_advisor tests evals scripts

format:
	ruff format --check sustainability_advisor tests evals scripts

typecheck:
	mypy sustainability_advisor

test:
	pytest

eval-offline:
	python3 -m evals.run_eval --mode offline

eval-live:
	RUN_LIVE_ADK_EVAL=true python3 -m evals.run_eval --mode adk

demo-offline:
	python3 -m sustainability_advisor.cli --demo-offline

run-web:
	adk web .

run-cli:
	python3 -m sustainability_advisor.cli

tf-init:
	cd terraform && terraform init -backend=false

tf-validate:
	cd terraform && terraform fmt -check -recursive && terraform validate

tf-plan:
	cd terraform && terraform plan -var-file=terraform.tfvars

deploy-agent-engine:
	python3 scripts/deploy_agent_engine.py --dry-run
