# practice-one: MCU Guide

A practice project: a chat agent that answers questions about Marvel films and TV shows from
our own database, running on local models through Ollama, plus a few list pages.

- Design: [docs/superpowers/specs/2026-12-01-mcu-guide-design.md](docs/superpowers/specs/2026-12-01-mcu-guide-design.md)
- Current plan: [docs/superpowers/plans/2026-12-01-mcu-guide-plan-1-data-import.md](docs/superpowers/plans/2026-12-01-mcu-guide-plan-1-data-import.md)

So far the backend can copy all [MCUAPI](https://github.com/AugustoMarcelo/mcuapi) data into
Postgres. Wikipedia, the agent and the web app come in later stages.

## Prerequisites (macOS)

- [Homebrew](https://brew.sh)
- Postgres 18 with pgvector, run as a background service:

  ```bash
  brew install postgresql@18 pgvector
  brew services start postgresql@18
  ```

  Homebrew doesn't put `postgresql@18` on your PATH. The Makefile finds it anyway. To use
  `psql` yourself, add `/opt/homebrew/opt/postgresql@18/bin` to your PATH.
- [uv](https://docs.astral.sh/uv/) (`brew install uv`). It installs Python 3.14 and the
  packages by itself.

No container runtime is needed. (Docker Desktop must not be used for this project.)

## First run

```bash
cp .env.example .env
make db-setup migrate import
```

- `db-setup` creates the `mcu_guide` and `mcu_guide_test` databases.
- `migrate` creates the tables.
- `import` copies everything from MCUAPI. It takes a few minutes because it stays under
  MCUAPI's limit of 100 requests per minute. Run it again whenever you want fresh data: it
  updates existing rows and removes ones that MCUAPI no longer has.

  As a safety check, the import stops without changing anything if a table would lose
  more than 10 rows and more than 20% of its rows at once. That usually means MCUAPI sent
  incomplete data. If MCUAPI really did remove that many records, run
  `cd backend && uv run mcu-guide import --allow-mass-delete`.

## Tests and checks

```bash
make test    # pytest, against the mcu_guide_test database
make check   # ruff lint + format check, mypy (strict)
make fmt     # fix formatting
```

CI runs the same checks on every push and pull request (`.github/workflows/backend.yml`).

## Data and secrets

Downloaded data (MCUAPI records, later Wikipedia text) lives only in your local database and
never goes into git. Test fixtures are small and invented. `.env` is git-ignored.
