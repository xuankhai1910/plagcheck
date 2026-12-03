# Standard commands (AGENTS.md §4). Recipes are plain commands so they run under cmd.exe or sh.
# Vietnamese file names crash Python on Windows' cp1252 console without UTF-8 mode.
export PYTHONUTF8 := 1

UV ?= uv

.PHONY: install lint fmt type test check migrate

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

check: lint type test

migrate:
	$(error migrate is available from M3 (Alembic is not set up yet))
