.PHONY: setup data index mcp demo test eval

setup:
	python -m pip install -e ".[dev]"

data:
	@echo "TODO (issue A4): build products.parquet from the dataset"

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
