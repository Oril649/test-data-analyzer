# `make run` installs everything and opens the dashboard. `make test` runs all checks.
PYTHON ?= python3
BIN = .venv/bin
SECOM_URL = https://archive.ics.uci.edu/static/public/179/secom.zip

.PHONY: run test data secom evaluate clean

run: data
	$(BIN)/chiptest dashboard

test: .venv/installed
	$(BIN)/ruff check .
	$(BIN)/ruff format --check .
	$(BIN)/mypy
	$(BIN)/pytest

# Create one made-up lot and load it.
data: .venv/installed
	$(BIN)/chiptest generate
	$(BIN)/chiptest load data/made_up_lot.csv

# Optional: download the real SECOM dataset (2 MB, CC BY 4.0) and load it.
secom: .venv/installed
	mkdir -p data/secom
	curl -fL -o data/secom/secom.zip $(SECOM_URL)
	unzip -oq data/secom/secom.zip -d data/secom
	$(BIN)/chiptest secom data/secom

evaluate: .venv/installed
	$(BIN)/chiptest evaluate

.venv/installed: pyproject.toml
	$(PYTHON) -m venv .venv
	$(BIN)/python -m pip install --quiet -e ".[dashboard,dev]"
	touch .venv/installed

# Removes only the generated data and the environment.
clean:
	rm -rf .venv data
