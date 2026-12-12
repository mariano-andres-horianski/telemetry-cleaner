"""Tests for SQLite persistence and relational SQL audit views."""

from __future__ import annotations

from pathlib import Path

from telemetry_qualifier.ingestion import load_telemetry_files
from telemetry_qualifier.pipeline import TelemetryPipeline
from telemetry_qualifier.storage import TelemetryDatabase


def test_sqlite_tables_and_views_reconcile(
    pipeline: TelemetryPipeline, tmp_path: Path
) -> None:
    sample_csv = Path(__file__).resolve().parents[1] / "data" / "sample_telemetry.csv"
    rows = load_telemetry_files(sample_csv)
    result = pipeline.process(rows, run_id="test-run-001")

    db_path = tmp_path / "telemetry.db"
    with TelemetryDatabase(db_path) as db:
        db.save_run(result)

        summary = db.get_audit_summary("test-run-001")
        qualified = db.get_qualified_cases("test-run-001")
        review = db.get_review_queue("test-run-001")

        raw_count = db.conn.execute(
            "SELECT COUNT(*) FROM raw_events WHERE run_id = ?", ("test-run-001",)
        ).fetchone()[0]
        hosts_count = db.conn.execute(
            "SELECT COUNT(*) FROM normalized_hosts WHERE run_id = ?", ("test-run-001",)
        ).fetchone()[0]
        cases_count = db.conn.execute(
            "SELECT COUNT(*) FROM qualified_cases WHERE run_id = ?", ("test-run-001",)
        ).fetchone()[0]
        filtered_count = db.conn.execute(
            "SELECT COUNT(*) FROM filtered_audit_log WHERE run_id = ?", ("test-run-001",)
        ).fetchone()[0]

    assert raw_count == summary["raw_rows_ingested"] == len(rows)
    assert hosts_count == len(result.normalized_hosts)
    assert cases_count == len(qualified) + len(review)
    assert filtered_count == summary["filtered_out_rows"] == len(result.filtered_records)
    assert summary["qualified_cases"] == len(qualified)
    assert summary["review_cases"] == len(review)
    assert summary["review_reason_counts"] == result.audit_summary.review_reason_counts
    assert summary["filter_reason_counts"] == result.audit_summary.filter_reason_counts
