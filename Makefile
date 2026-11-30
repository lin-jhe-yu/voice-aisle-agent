.PHONY: setup data index voices mcp demo test eval live

setup:
	python -m pip install -e ".[dev]"

data:
	python -m voice_aisle_agent.data.build_products --download

index:
	scripts/build_index.sh --test-queries

voices:
	./scripts/download_voice_models.sh

# @: make must not echo the command, because stdout is the server's protocol channel.
mcp:
	@./scripts/run_mcp.sh

demo:
	./scripts/run_ui.sh

test:
	python -m pytest

eval:
	.venv-eval/bin/python eval/run_proofagent.py $(EVAL_ARGS)

live:
	@set -a; [ -f .env ] && . ./.env; set +a; python -m pytest tests/live -m live -v -rs
