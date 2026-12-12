"""Command-line interface for the Telemetry Deduplication & Case Qualifier."""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from telemetry_qualifier.exporter import export_outputs, format_audit_summary
from telemetry_qualifier.ingestion import load_telemetry_files
from telemetry_qualifier.pipeline import TelemetryPipeline
from telemetry_qualifier.storage import TelemetryDatabase


def _parse_as_of_date(raw: str | None) -> datetime:
    if raw is None:
        return datetime.now(timezone.utc)
    try:
        parsed = datetime.strptime(raw.strip(), "%Y-%m-%d")
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"Invalid --as-of date '{raw}'; expected YYYY-MM-DD"
        ) from exc
    return parsed.replace(tzinfo=timezone.utc)


def build_parser() -> argparse.ArgumentParser:
    """Construct the CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="telemetry-qualifier",
        description="Deduplicate raw software telemetry and qualify compliance cases.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser(
        "run",
        help="Ingest CSV/JSON telemetry, qualify accounts, write outputs, and persist to SQLite.",
    )
    run_parser.add_argument(
        "--input",
        nargs="+",
        required=True,
        help="One or more input telemetry files (.csv, .json, .jsonl).",
    )
    run_parser.add_argument(
        "--output-dir",
        default="output",
        help="Directory for qualified_cases, review_queue, filtered_out, and audit_summary files (default: output).",
    )
    run_parser.add_argument(
        "--db",
        default=None,
        help="SQLite database path (default: <output-dir>/telemetry.db).",
    )
    run_parser.add_argument(
        "--as-of",
        default=None,
        help="Reference date in YYYY-MM-DD for stale telemetry evaluation (default: current UTC date).",
    )
    run_parser.add_argument(
        "--stale-days",
        type=int,
        default=180,
        help="Number of days after which telemetry is considered stale (default: 180).",
    )

    audit_parser = subparsers.add_parser(
        "audit",
        help="Query SQLite audit views for a stored qualification run.",
    )
    audit_parser.add_argument(
        "--db",
        required=True,
        help="Path to an existing telemetry SQLite database.",
    )
    audit_parser.add_argument(
        "--run-id",
        default=None,
        help="Specific run_id to inspect (defaults to latest run).",
    )

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint returning an exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "run":
        as_of_dt = _parse_as_of_date(args.as_of)
        output_dir = Path(args.output_dir)
        db_path = Path(args.db) if args.db else output_dir / "telemetry.db"

        rows = load_telemetry_files(args.input)
        pipeline = TelemetryPipeline(as_of=as_of_dt, stale_days=args.stale_days)
        result = pipeline.process(rows)

        with TelemetryDatabase(db_path) as db:
            db.save_run(result)

        exported = export_outputs(result, output_dir)
        print(format_audit_summary(result.audit_summary))
        print("-" * 64)
        print(f"SQLite DB written to: {db_path}")
        print(f"Output directory    : {output_dir}")
        for key, path in exported.items():
            print(f"  - {key}: {path.name}")
        return 0

    if args.command == "audit":
        db_path = Path(args.db)
        if not db_path.exists():
            print(f"Error: SQLite database not found: {db_path}", file=sys.stderr)
            return 1

        with TelemetryDatabase(db_path) as db:
            try:
                summary = db.get_audit_summary(run_id=args.run_id)
            except ValueError as exc:
                print(f"Error: {exc}", file=sys.stderr)
                return 1

        print(format_audit_summary(summary))
        return 0

    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
