"""Command line entry point: `uv run mcu-guide import` (see `[project.scripts]` in
pyproject.toml)."""

import argparse
import sys
from collections.abc import Sequence

import httpx

from mcu_guide.config import Settings, get_settings
from mcu_guide.db.base import make_engine, make_session_factory
from mcu_guide.importer.mcuapi_client import McuApiClient, McuApiError
from mcu_guide.importer.run import MassDeleteError, run_import


def main(argv: Sequence[str] | None = None) -> int:
    """Returns the process exit code: 0 on success, 1 on failure."""
    parser = argparse.ArgumentParser(prog="mcu-guide", description="MCU Guide backend commands.")
    commands = parser.add_subparsers(dest="command", required=True)
    import_parser = commands.add_parser("import", help="Copy all MCUAPI data into the database.")
    import_parser.add_argument(
        "--allow-mass-delete",
        action="store_true",
        help="Let the import delete a large part of a table (for when MCUAPI really did "
        "remove that many records).",
    )
    args = parser.parse_args(argv)

    settings = get_settings()
    match args.command:
        case "import":
            return import_command(settings, allow_mass_delete=args.allow_mass_delete)
        case _:
            parser.error(f"unknown command {args.command}")


def import_command(settings: Settings, allow_mass_delete: bool = False) -> int:
    engine = make_engine(settings.database_url)
    client = build_client(settings)
    try:
        report = run_import(
            make_session_factory(engine), client, allow_mass_delete=allow_mass_delete
        )
    except McuApiError as error:
        print(f"Import failed: {error}. The database was not changed.", file=sys.stderr)
        return 1
    except MassDeleteError as error:
        print(
            f"Import stopped: {error}. The database was not changed.\n"
            "MCUAPI may have sent incomplete data. If it really removed these records, run "
            "`uv run mcu-guide import --allow-mass-delete` in backend/.",
            file=sys.stderr,
        )
        return 1
    finally:
        client.close()
        engine.dispose()
    print(report.summary())
    return 0


def build_client(settings: Settings) -> McuApiClient:
    """The real MCUAPI client. The tests replace this function with one that returns a
    client for the fake MCUAPI."""
    http = httpx.Client(headers={"User-Agent": settings.http_user_agent}, timeout=30.0)
    return McuApiClient(
        http,
        base_url=settings.mcuapi_base_url,
        min_interval_s=settings.mcuapi_min_request_interval_s,
    )
