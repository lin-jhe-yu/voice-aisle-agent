.PHONY: setup data index mcp demo test eval live

setup:
	python -m pip install -e ".[dev]"

data:
	python -m voice_aisle_agent.data.build_products --download

index:
	scripts/build_index.sh --test-queries

mcp:
	@echo "TODO (issue A7): start the MCP server"

demo:
	./scripts/run_ui.sh

test:
	python -m pytest

eval:
	.venv-eval/bin/python eval/run_proofagent.py $(EVAL_ARGS)

live:
	@set -a; [ -f .env ] && . ./.env; set +a; python -m pytest tests/live -m live -v -rs
