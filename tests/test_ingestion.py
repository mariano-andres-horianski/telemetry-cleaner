"""Tests for CSV, JSON, and JSONL telemetry ingestion."""

from __future__ import annotations

import json
from pathlib import Path

from telemetry_qualifier.ingestion import load_telemetry_files


def test_load_csv_normalizes_headers_and_missing_fields(tmp_path: Path) -> None:
    csv_path = tmp_path / "telemetry.csv"
    csv_path.write_text(
        " MAC_ADDRESS , hostname , user_email , company_domain , product , version , license_status , last_seen_at \n"
        "AA:BB:CC:11:22:33, ws-01 , ops@acme.com , acme.com , SketchUp Pro , 2024 , unlicensed , 2026-12-01T10:00:00Z\n",
        encoding="utf-8",
    )

    rows = load_telemetry_files(csv_path)
    assert len(rows) == 1
    assert rows[0].raw_row_id == 1
    assert rows[0].source_file == "telemetry.csv"
    assert rows[0].row_number == 1
    assert rows[0].mac_address == "AA:BB:CC:11:22:33"
    assert rows[0].hostname == "ws-01"


def test_load_json_array_and_wrapped_object(tmp_path: Path) -> None:
    arr_path = tmp_path / "array.json"
    arr_path.write_text(
        json.dumps(
            [
                {
                    "mac_address": "11:22:33:44:55:66",
                    "hostname": "host-a",
                    "product": "AutoCAD",
                    "license_status": "unlicensed",
                    "last_seen_at": "2026-11-10T09:00:00Z",
                }
            ]
        ),
        encoding="utf-8",
    )

    wrapped_path = tmp_path / "wrapped.json"
    wrapped_path.write_text(
        json.dumps(
            {
                "records": [
                    {
                        "MAC_ADDRESS": "11:22:33:44:55:77",
                        "hostname": "host-b",
                        "user_email": None,
                        "company_domain": "beta.io",
                        "product": "Revit",
                        "version": "2025",
                        "license_status": "pirated",
                        "last_seen_at": "2026-11-11T09:00:00Z",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    rows = load_telemetry_files([arr_path, wrapped_path])
    assert len(rows) == 2
    assert [r.raw_row_id for r in rows] == [1, 2]
    assert rows[0].user_email == ""
    assert rows[1].user_email == ""
    assert rows[1].source_file == "wrapped.json"


def test_load_jsonl(tmp_path: Path) -> None:
    jsonl_path = tmp_path / "events.jsonl"
    jsonl_path.write_text(
        json.dumps(
            {
                "mac_address": "AA:BB:CC:00:00:01",
                "hostname": "h1",
                "company_domain": "demo.org",
                "product": "Rhino 3D",
                "version": "8",
                "license_status": "unlicensed",
                "last_seen_at": "2026-12-01T12:00:00Z",
            }
        )
        + "\n\n"
        + json.dumps(
            {
                "mac_address": "AA:BB:CC:00:00:02",
                "hostname": "h2",
                "company_domain": "demo.org",
                "product": "Rhino 3D",
                "version": "8",
                "license_status": "licensed",
                "last_seen_at": "2026-12-02T12:00:00Z",
            }
        )
        + "\n",
        encoding="utf-8",
    )

    rows = load_telemetry_files(jsonl_path)
    assert len(rows) == 2
    assert rows[0].hostname == "h1"
    assert rows[1].license_status == "licensed"
