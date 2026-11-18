.PHONY: setup data index mcp demo test eval live

setup:
	python -m pip install -e ".[dev]"

data:
	@echo "TODO (issue A4): build products.parquet from the dataset"

index:
	@echo "TODO (issue A6): build the vector index"

mcp:
	@echo "TODO (issue A7): start the MCP server"

demo:
	@echo "TODO (issue A11): start the Streamlit app"

test:
	python -m pytest

eval:
	@echo "TODO (issue B13): run the ProofAgent evaluation"

live:
	@set -a; [ -f .env ] && . ./.env; set +a; python -m pytest tests/live -m live -v -rs
