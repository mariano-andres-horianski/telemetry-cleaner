"""End-to-end CLI tests for run and audit commands on CSV and JSON inputs."""

from __future__ import annotations

import csv
import json
from pathlib import Path

from telemetry_qualifier.cli import main


def test_cli_run_and_audit_csv(tmp_path: Path, capsys) -> None:
    sample_csv = Path(__file__).resolve().parents[1] / "data" / "sample_telemetry.csv"
    out_dir = tmp_path / "out_csv"
    db_path = out_dir / "telemetry.db"

    exit_code = main(
        [
            "run",
            "--input",
            str(sample_csv),
            "--output-dir",
            str(out_dir),
            "--db",
            str(db_path),
            "--as-of",
            "2026-12-12",
        ]
    )
    assert exit_code == 0
    captured = capsys.readouterr().out
    assert "Raw rows ingested" in captured

    expected_files = [
        "qualified_cases.json",
        "qualified_cases.csv",
        "review_queue.json",
        "review_queue.csv",
        "filtered_out.json",
        "filtered_out.csv",
        "audit_summary.json",
        "telemetry.db",
    ]
    for fname in expected_files:
        assert (out_dir / fname).exists(), f"Missing output file: {fname}"

    qualified_json = json.loads((out_dir / "qualified_cases.json").read_text(encoding="utf-8"))
    atelier = next(c for c in qualified_json if c["company_domain"] == "atelier-norte.com")
    assert atelier["distinct_host_count"] == 2
    assert atelier["raw_event_count"] == 7

    with (out_dir / "qualified_cases.csv").open("r", encoding="utf-8", newline="") as f:
        csv_rows = list(csv.DictReader(f))
    assert len(csv_rows) == len(qualified_json)

    audit_code = main(["audit", "--db", str(db_path)])
    assert audit_code == 0
    audit_out = capsys.readouterr().out
    assert "QUALIFIED cases" in audit_out
    assert "NEEDS_HUMAN_REVIEW cases" in audit_out


def test_cli_run_json_input(tmp_path: Path) -> None:
    sample_json = Path(__file__).resolve().parents[1] / "data" / "sample_telemetry.json"
    out_dir = tmp_path / "out_json"
    db_path = out_dir / "telemetry.db"

    exit_code = main(
        [
            "run",
            "--input",
            str(sample_json),
            "--output-dir",
            str(out_dir),
            "--db",
            str(db_path),
            "--as-of",
            "2026-12-12",
        ]
    )
    assert exit_code == 0

    qualified = json.loads((out_dir / "qualified_cases.json").read_text(encoding="utf-8"))
    review = json.loads((out_dir / "review_queue.json").read_text(encoding="utf-8"))
    summary = json.loads((out_dir / "audit_summary.json").read_text(encoding="utf-8"))

    assert len(qualified) == 1
    assert qualified[0]["company_domain"] == "lumina-arch.com"
    assert qualified[0]["distinct_host_count"] == 2
    assert len(review) == 1
    assert review[0]["reason_codes"] == ["PERSONAL_EMAIL_DOMAIN"]
    assert summary["raw_rows_ingested"] == 6
    assert summary["duplicate_pings_collapsed"] == 1
    assert summary["valid_license_rows_filtered"] == 1
