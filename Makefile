# Standard commands (AGENTS.md §4). Recipes are plain commands so they run under cmd.exe or sh.
# Vietnamese file names crash Python on Windows' cp1252 console without UTF-8 mode.
export PYTHONUTF8 := 1

UV ?= uv
COMPOSE ?= docker compose
# Run a command in the dev image (poppler, Noto fonts, WeasyPrint libs) with the repo mounted.
# The source is bind-mounted (editable install), so the image is rebuilt only when its inputs
# change: targets that use the image depend on $(DEV_STAMP). Force a rebuild with make image.
IN_DOCKER = $(COMPOSE) run --rm tools
DEV_STAMP = storage/.dev-image.stamp
STAMP = $(UV) run python -c "import pathlib, sys; p = pathlib.Path(sys.argv[1]); p.parent.mkdir(parents=True, exist_ok=True); p.touch()"

# make quick T=tests/unit/test_zones.py: the tests of the module being changed (default: all unit).
# pytest-xdist pays ~2 s to start its workers: worth it for a folder, not for one file
# (findings/dev-speed.md). N=<workers> forces it.
T ?= tests/unit
N ?=
XDIST = $(if $(N),-n $(N),$(if $(filter %.py,$(T)),,-n auto))
# make plag-set / eval-plag SEED=20261204: one seed instead of Settings.evaluation.plag_seeds.
SEED ?=
SEED_ARG = $(if $(SEED),--seed $(SEED))

CORPUS ?= data/samples

.PHONY: install image quick lint fmt type test cov test-docker test-int test-int-down check check-local char-scan cross-check cross-check-labels plag-set eval-plag eval-plag-labels remap-labels demo worker-mem up down migrate fixtures spike gate-check zone-ranges code-diff page-gate

install:
	$(UV) sync

image:
	$(COMPOSE) build tools
	$(STAMP) $(DEV_STAMP)

$(DEV_STAMP): Dockerfile pyproject.toml uv.lock
	$(COMPOSE) build tools
	$(STAMP) $(DEV_STAMP)

# Every commit (AGENTS.md §5.4): lint + type + the tests of T (in parallel for a folder), stop at
# the first failure, no coverage.
quick:
	$(UV) run ruff check .
	$(UV) run ruff format --check .
	$(UV) run mypy
	$(UV) run pytest -x -q $(XDIST) -m "not integration and not docker" $(T)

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
	$(UV) run pytest -q -n auto -m "not integration and not docker"

# Coverage of the host tests: end of a milestone.
cov:
	$(UV) run pytest -m "not integration and not docker" --cov --cov-report=term-missing:skip-covered

# Everything except `integration`, inside the dev image (includes the `docker` tests).
test-docker: $(DEV_STAMP)
	$(IN_DOCKER) pytest -q -n auto -m "not integration" -p no:cacheprovider

# Self-contained (PLAN M4 T1): its own compose project `plagcheck-int` on other host ports, with
# a synthetic corpus (storage/int, invented text) and a webhook receiver; the dev stack of
# `make up` is not touched. Left running afterwards for inspection: make test-int-down.
INT_COMPOSE = $(COMPOSE) -p plagcheck-int -f docker-compose.yml -f tests/integration/compose.int.yml
INT_DIR = storage/int
test-int test-int-down: export POSTGRES_PORT := 55433
test-int test-int-down: export REDIS_PORT := 56380
test-int test-int-down: export API_PORT := 18000
test-int test-int-down: export RECEIVER_PORT := 18080
test-int test-int-down: export CORPUS_HOST_DIR := ./$(INT_DIR)/corpus
test-int: export PLAGCHECK_INFRA__DATABASE_URL := postgresql+psycopg://plagcheck:change-me@localhost:55433/plagcheck
test-int: export PLAGCHECK_INFRA__REDIS_URL := redis://localhost:56380/0
test-int: export INT_DIR := $(INT_DIR)
test-int:
	$(UV) run python -m tests.integration.make_int_set $(INT_DIR)
	$(INT_COMPOSE) build api
	$(INT_COMPOSE) up -d --wait postgres redis receiver
	$(INT_COMPOSE) run --rm --no-deps api alembic upgrade head
	$(INT_COMPOSE) up -d --wait --force-recreate api worker worker-io beat
	$(UV) run pytest -m integration

test-int-down:
	$(INT_COMPOSE) down -v

# Without FILE: lint + type + test. With FILE (task for the demo UI, 2026-12-07): check FILE
# against the 22-sample corpus of make demo (eval/check_live.py), write result.json, report.pdf
# and highlight.pdf to storage/demo/live/<FILE without extension>/ (replaced on every run), print
# the score, level, passages and paths. FILE: a PDF inside the repository with an ASCII name
# (e.g. data/check/bai.pdf), or a sample id (FILE=S17). Errors: one line "LỖI <CODE>: ..." on
# stderr, exit 2 (bad input), 3 (quality gate), 1 (internal); docs/result-schema.md.
# Quiet recipe: make must not echo FILE (it may hold a student's name, AGENTS.md §2.6).
ifdef FILE
check: $(DEV_STAMP)
	@$(COMPOSE) --progress quiet run --rm tools python -m eval.check_live "$(FILE)" $(ARGS)
else
check: lint type test
endif

# The former make check FILE=: check FILE against every PDF of CORPUS and print the score and
# every matched sentence pair (text) on stdout, e.g. make check-local FILE=S20 CORPUS=data/samples.
# Corpus index cache: storage/cache/index (git-ignored).
check-local: $(DEV_STAMP)
	@$(COMPOSE) --progress quiet run --rm tools python -m plagcheck.cli check-local "$(FILE)" --corpus "$(CORPUS)" $(ARGS)

# Synthetic Vietnamese PDFs + truth JSON into tests/fixtures/out (git-ignored).
fixtures:
	$(UV) run python tests/fixtures/make_pdfs.py tests/fixtures/out

# Extraction spike (M0): pdfplumber vs poppler pdftotext on data/samples + synthetic fixtures.
# Runs in the dev image only (poppler, Noto fonts). Outputs counts only into eval/out (git-ignored).
spike: $(DEV_STAMP)
	$(IN_DOCKER) python tests/fixtures/make_pdfs.py tests/fixtures/out
	$(IN_DOCKER) python -m eval.extract_spike --samples data/samples --fixtures tests/fixtures/out --out eval/out

# The engine's quality gate on data/samples (ids of eval/out/sample_ids.tsv, never assigned here)
# and on fresh fixtures, against eval/expected_gates.tsv and the truth JSON. Exit 1 if a required
# row fails. Counts only; table in eval/out/gate_check.md. Docker image only (poppler).
gate-check: $(DEV_STAMP)
	$(IN_DOCKER) python -m eval.gate_check

# Page ranges of every zone and the speed of extraction + gate + zones + normalize + segment on
# every sample with an id (counts only; eval/out/zone_ranges.md). Docker image only.
zone-ranges: $(DEV_STAMP)
	$(IN_DOCKER) python -m eval.zone_ranges --all

# Characters outside standard Vietnamese + ASCII + common punctuation on every sample that passes
# the gate (code points and counts only; eval/out/char_scan.md). Docker image only.
char-scan: $(DEV_STAMP)
	$(IN_DOCKER) python -m eval.char_scan

# Lines that change zone when code is also found by content (M2 task 11): counts only in
# eval/out/code_diff.md. Exit 4 when the stop rule of PLAN task 11 fires.
code-diff: $(DEV_STAMP)
	$(IN_DOCKER) python -m eval.code_diff

# Per-page gate (M2 task 12): pages each rule would exclude, garbage pages of the fixtures.
page-gate: $(DEV_STAMP)
	$(IN_DOCKER) python -m eval.page_gate

# Leave-one-out cross-check of the samples that pass the gate (M2 task 8): counts in
# eval/out/cross_check.md, sentence pairs WITH TEXT in eval/out/cross_check_pairs.md and passages
# to label in eval/out/cross_check_passages.md (git-ignored; empty cells first, with the agent's
# drafts of eval/labels/cross_check_drafts.tsv).
cross-check: $(DEV_STAMP)
	$(IN_DOCKER) python -m eval.cross_check

# Owner labels of a filled passages file moved onto sentence pairs (ids and token positions only):
# eval/labels/cross_check_labels.tsv. Refuses a passages file from another run or with empty cells;
# exit 6 when a sentence pair would get chep from one passage and khuon from another.
# ARGS=--keep-existing: label only pairs that have none, log the disagreements instead.
PASSAGES ?= eval/out/cross_check_passages.md
cross-check-labels: $(DEV_STAMP)
	$(IN_DOCKER) python -m eval.cross_check --labels-from $(PASSAGES) $(ARGS)

# Synthetic plagiarism sets (M2 task 9): one set of 8 PDFs + truth (ids only) per seed of
# Settings.evaluation.plag_seeds, in eval/datasets/plag-m2.11/<seed>/ (git-ignored, holds sample
# text). eval/datasets/plag/ keeps the m2.10 sets: 20261204 is the frozen demo set.
# Fails if a truth sentence is not found on its page.
plag-set: $(DEV_STAMP)
	$(IN_DOCKER) python -m eval.make_plagiarism $(SEED_ARG)

# Precision / recall on every seed's set (M2 task 10): eval/out/eval_plag.md. Exit 5 when
# criterion 6 fails (mixed recall: mean over the seeds and lowest seed, DECISIONS 2026-12-07).
eval-plag: $(DEV_STAMP)
	$(IN_DOCKER) python -m eval.eval_plagiarism $(SEED_ARG)

# Token positions of the owner labels and agent drafts moved from split_join off to on (PLAN
# "Sau demo" 1 (ii)): counts in eval/out/remap_labels.md, exit 1 if a side cannot be moved.
# ARGS="--write --version m2.11" rewrites the files (sides that cannot move: *.unmapped.tsv).
remap-labels: $(DEV_STAMP)
	$(IN_DOCKER) python -m eval.remap_labels $(ARGS)

# Owner labels of a filled eval/out/eval_plag_unlabelled.md added to eval/labels/ (ids only).
eval-plag-labels: $(DEV_STAMP)
	$(IN_DOCKER) python -m eval.eval_plagiarism --labels-from eval/out/eval_plag_unlabelled.md

# Memory of a worker child per check (PLAN M4 T5, findings/worker-ram.md): the corpus of CORPUS in
# a parent, one forked child running the check path on samples; ids and MiB only, in eval/out.
# e.g. make worker-mem ARGS="--same S15 --n 6 --self-match --trim --out eval/out/x.tsv"
worker-mem: $(DEV_STAMP)
	$(IN_DOCKER) python -m eval.worker_mem --corpus $(CORPUS) $(ARGS)

# Demo of 2026-12-09 (PLAN "Demo 2026-12-09"): three checks (synthetic mixed, synthetic
# verbatim, held-out sample S25) against the 22-sample corpus; result.json, report.pdf and
# highlight.pdf in storage/demo/<case>/ (git-ignored). Needs make plag-set for the first seed.
demo: $(DEV_STAMP)
	@$(COMPOSE) --progress quiet run --rm tools python -m eval.demo $(ARGS)

# postgres + redis, then the migrations, then api + both workers + beat (built from the runtime image).
up:
	$(COMPOSE) build api
	$(COMPOSE) up -d --wait postgres redis
	$(COMPOSE) run --rm --no-deps api alembic upgrade head
	$(COMPOSE) up -d --wait api worker worker-io beat

down:
	$(COMPOSE) down

# Alembic upgrade head against the compose postgres (from the host: PLAGCHECK_INFRA__DATABASE_URL).
migrate:
	$(UV) run alembic upgrade head
