.PHONY: install test lint demo eval api ui

install:
	pip install -e ".[llm,api,ui,dev,eval]"

test:
	pytest

lint:
	ruff check .

demo:  ## offline end-to-end run on a generated dataset
	python -m eval.datasets
	autoanalyst run examples/sales.csv --provider mock-noisy

eval:  ## offline harness validation; use --providers anthropic,openai for real results
	python -m eval.run_eval --repeats 3

api:
	autoanalyst serve

ui:
	streamlit run app/streamlit_app.py
