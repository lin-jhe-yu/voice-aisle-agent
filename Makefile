.PHONY: setup data index mcp demo test eval

setup:
	python -m pip install -e ".[dev]"

data:
	python -m voice_aisle_agent.data.build_products --download

index:
	@echo "TODO (issue A6): build the vector index"

mcp:
	@echo "TODO (issue A7): start the MCP server"

demo:
	./scripts/run_ui.sh

test:
	python -m pytest

eval:
	@echo "TODO (issue B13): run the ProofAgent evaluation"
