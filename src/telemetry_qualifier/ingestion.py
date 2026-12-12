"""CSV, JSON, and JSONL ingestion for raw software telemetry records."""

from __future__ import annotations

import csv
import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from telemetry_qualifier.models import RawTelemetryRow

_TELEMETRY_FIELDS = (
    "mac_address",
    "hostname",
    "user_email",
    "company_domain",
    "product",
    "version",
    "license_status",
    "last_seen_at",
)


def _normalize_record_dict(raw: dict[Any, Any]) -> dict[str, str]:
    """Lowercase keys and coerce values to stripped strings."""
    normalized: dict[str, str] = {}
    for key, value in raw.items():
        if key is None:
            continue
        clean_key = str(key).strip().lower()
        normalized[clean_key] = "" if value is None else str(value).strip()
    return {field: normalized.get(field, "") for field in _TELEMETRY_FIELDS}


def _read_csv_records(path: Path) -> list[tuple[int, dict[str, str]]]:
    records: list[tuple[int, dict[str, str]]] = []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            return records
        for idx, row in enumerate(reader, start=1):
            records.append((idx, _normalize_record_dict(row)))
    return records


def _read_json_records(path: Path) -> list[tuple[int, dict[str, str]]]:
    with path.open("r", encoding="utf-8-sig") as handle:
        payload = json.load(handle)

    if isinstance(payload, list):
        items = payload
    elif isinstance(payload, dict):
        items = payload.get("records")
        if items is None:
            items = payload.get("events")
        if not isinstance(items, list):
            raise TypeError(
                f"JSON object in {path} must contain a 'records' or 'events' list"
            )
    else:
        raise TypeError(f"Unsupported JSON root type in {path}: {type(payload).__name__}")

    records: list[tuple[int, dict[str, str]]] = []
    for idx, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            raise TypeError(f"Record #{idx} in {path} is not a JSON object")
        records.append((idx, _normalize_record_dict(item)))
    return records


def _read_jsonl_records(path: Path) -> list[tuple[int, dict[str, str]]]:
    records: list[tuple[int, dict[str, str]]] = []
    with path.open("r", encoding="utf-8-sig") as handle:
        for line_num, line in enumerate(handle, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            item = json.loads(stripped)
            if not isinstance(item, dict):
                raise TypeError(f"Line {line_num} in {path} is not a JSON object")
            records.append((line_num, _normalize_record_dict(item)))
    return records


def load_telemetry_files(paths: str | Path | Iterable[str | Path]) -> list[RawTelemetryRow]:
    """Load raw telemetry rows from one or more CSV, JSON, or JSONL files."""
    if isinstance(paths, (str, Path)):
        path_list = [Path(paths)]
    else:
        path_list = [Path(p) for p in paths]

    if not path_list:
        raise ValueError("At least one input file path must be provided")

    rows: list[RawTelemetryRow] = []
    next_raw_id = 1

    for path in path_list:
        if not path.exists():
            raise FileNotFoundError(f"Input telemetry file not found: {path}")

        suffix = path.suffix.lower()
        if suffix == ".csv":
            parsed = _read_csv_records(path)
        elif suffix == ".json":
            parsed = _read_json_records(path)
        elif suffix == ".jsonl":
            parsed = _read_jsonl_records(path)
        else:
            raise ValueError(
                f"Unsupported telemetry file format '{path.suffix}' for {path}; expected .csv, .json, or .jsonl"
            )

        for row_number, fields in parsed:
            rows.append(
                RawTelemetryRow(
                    raw_row_id=next_raw_id,
                    source_file=path.name,
                    row_number=row_number,
                    mac_address=fields["mac_address"],
                    hostname=fields["hostname"],
                    user_email=fields["user_email"],
                    company_domain=fields["company_domain"],
                    product=fields["product"],
                    version=fields["version"],
                    license_status=fields["license_status"],
                    last_seen_at=fields["last_seen_at"],
                )
            )
            next_raw_id += 1

    return rows
