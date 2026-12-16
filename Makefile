# Developer entry points. The engine virtualenv lives in engine/.venv (see README).
PY ?= engine/.venv/bin/python
ifeq ($(OS),Windows_NT)
PY = engine/.venv/Scripts/python.exe
endif

.PHONY: test test-engine test-ui lint eval eval-ai corpus

test: test-engine test-ui

test-engine:
	cd engine && ../$(PY) -m pytest

test-ui:
	cd apps/desktop && npm run typecheck && npm run lint && npm test

lint:
	cd engine && ../$(PY) -m ruff check src tests evaluation && ../$(PY) -m ruff format --check src tests evaluation

# Regenerates the synthetic corpus and writes reports/eval_<date>.md (no AI calls).
eval:
	cd engine && ../$(PY) -m evaluation.run_eval

# Same, plus field-level F1 of the AI extraction. Needs ANTHROPIC_API_KEY; costs money.
eval-ai:
	cd engine && ../$(PY) -m evaluation.run_eval --with-ai

corpus:
	cd engine && ../$(PY) -m evaluation.corpus
