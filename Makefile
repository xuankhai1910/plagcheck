# Standard commands (AGENTS.md §4). Recipes are plain commands so they run under cmd.exe or sh.
# Vietnamese file names crash Python on Windows' cp1252 console without UTF-8 mode.
export PYTHONUTF8 := 1

UV ?= uv
COMPOSE ?= docker compose
# Run a command in the dev image (poppler, Noto fonts, WeasyPrint libs) with the repo mounted.
IN_DOCKER = $(COMPOSE) run --rm --build tools

.PHONY: install lint fmt type test test-docker test-int check up down migrate fixtures spike gate-check zone-ranges

install:
	$(UV) sync

lint:
	$(UV) run ruff check .
	$(UV) run ruff format --check .

fmt:
	$(UV) run ruff check --fix .
	$(UV) run ruff format .

type:
	$(UV) run mypy

# Pure-Python tests: run on the Windows host. Tests needing poppler/WeasyPrint are marked
# `docker`, tests needing postgres/redis are marked `integration`; both are excluded here.
test:
	$(UV) run pytest -m "not integration and not docker" --cov --cov-report=term-missing:skip-covered

# Everything except `integration`, inside the dev image (includes the `docker` tests).
test-docker:
	$(IN_DOCKER) pytest -m "not integration" -p no:cacheprovider

# Needs `make up` first: talks to postgres/redis published on localhost.
test-int:
	$(UV) run pytest -m integration

check: lint type test

# Synthetic Vietnamese PDFs + truth JSON into tests/fixtures/out (git-ignored).
fixtures:
	$(UV) run python tests/fixtures/make_pdfs.py tests/fixtures/out

# Extraction spike (M0): pdfplumber vs poppler pdftotext on data/samples + synthetic fixtures.
# Runs in the dev image only (poppler, Noto fonts). Outputs counts only into eval/out (git-ignored).
spike:
	$(IN_DOCKER) python tests/fixtures/make_pdfs.py tests/fixtures/out
	$(IN_DOCKER) python -m eval.extract_spike --samples data/samples --fixtures tests/fixtures/out --out eval/out

# The engine's quality gate on data/samples (ids of eval/out/sample_ids.tsv, never assigned here)
# and on fresh fixtures, against eval/expected_gates.tsv and the truth JSON. Exit 1 if a required
# row fails. Counts only; table in eval/out/gate_check.md. Docker image only (poppler).
gate-check:
	$(IN_DOCKER) python -m eval.gate_check

# Page ranges of every zone and the speed of extraction + gate + zones + normalize + segment on
# every sample with an id (counts only; eval/out/zone_ranges.md). Docker image only.
zone-ranges:
	$(IN_DOCKER) python -m eval.zone_ranges --all

up:
	$(COMPOSE) up -d --wait postgres redis

down:
	$(COMPOSE) down

migrate:
	$(error migrate is available from M3 (Alembic is not set up yet))
