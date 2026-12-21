PY ?= python3
SHELL := /bin/bash

.PHONY: install demo api test study verify docker-build clean

install:
	$(PY) -m pip install -r requirements.txt
	$(PY) -m pip install -e . --no-deps

# Seeded corpus, all four demo packs, study, and the HTML report.
# Works with the offline scripted backend. Set OPENAI-compatible env vars to
# replace the scripted root with a real model.
demo:
	$(PY) -m atlas.cli demo

# Rebuild the demo data, then serve the UI at http://127.0.0.1:8080
api:
	$(PY) -m atlas.cli seed --reset
	$(PY) -m uvicorn atlas.api.app:app --host 127.0.0.1 --port 8080

test:
	$(PY) -m pytest -q

study:
	$(PY) -m study.run_study --docs 100 --seeds 3

verify:
	$(PY) -m atlas.cli verify

docker-build:
	docker build -t atlas-rlm/api:0.1.0 .
	docker build -f deploy/Dockerfile.sandbox -t atlas-rlm/sandbox:0.1.0 .

clean:
	rm -rf data runs study/results/*.json
