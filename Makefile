# Task runner. Run `make <target>` from the repo root.
# Backend commands run inside backend/ through uv, which manages the Python version and packages.

# Homebrew installs postgresql@18 "keg-only", so its tools are not on PATH by default.
# Override if yours live elsewhere: `make db-setup PG_BIN=/path/to/bin`.
PG_BIN ?= /opt/homebrew/opt/postgresql@18/bin

DATABASES := mcu_guide mcu_guide_test

# Extra options for `make eval`, for example: make eval ARGS="--category plot".
ARGS ?=

.PHONY: db-setup migrate import wiki embed chat eval test check fmt

## Create the main and the test database (skips any that already exist).
db-setup:
	@for db in $(DATABASES); do \
		if $(PG_BIN)/psql -lqt | cut -d '|' -f 1 | grep -qw "$$db"; then \
			echo "$$db already exists"; \
		else \
			$(PG_BIN)/createdb "$$db" && echo "created $$db"; \
		fi; \
	done

## Bring the main database schema up to date.
migrate:
	cd backend && uv run alembic upgrade head

## Copy all MCUAPI data into the main database.
import:
	cd backend && uv run mcu-guide import

## Match titles to Wikipedia, store their story text as chunks, and embed it (needs Ollama).
wiki:
	cd backend && uv run mcu-guide wiki

## Embed only the chunks that still need it (after Ollama was down, or a new EMBED_MODEL).
embed:
	cd backend && uv run mcu-guide embed

## Ask the agent questions in the terminal (needs Ollama and the chat model: see README).
chat:
	cd backend && uv run mcu-guide chat

## Run the eval: every question through the agent (needs Ollama). Options: make eval ARGS="--help".
eval:
	cd backend && uv run mcu-guide eval $(ARGS)

## Run the tests (they use the test database).
test:
	cd backend && uv run pytest

## Lint, formatting and type checks, the same as CI.
check:
	cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy src tests

## Fix formatting and the lint problems ruff can fix by itself.
fmt:
	cd backend && uv run ruff format . && uv run ruff check --fix .
