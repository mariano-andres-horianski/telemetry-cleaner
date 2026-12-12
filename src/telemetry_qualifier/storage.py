"""SQLite persistence layer with audit views for telemetry qualification runs."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from telemetry_qualifier.models import PipelineResult

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS ingestion_runs (
    run_id TEXT PRIMARY KEY,
    as_of_date TEXT NOT NULL,
    stale_days INTEGER NOT NULL,
    raw_rows_ingested INTEGER NOT NULL,
    host_version_rows_collapsed INTEGER NOT NULL,
    distinct_hosts_identified INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS raw_events (
    run_id TEXT NOT NULL,
    raw_row_id INTEGER NOT NULL,
    source_file TEXT NOT NULL,
    row_number INTEGER NOT NULL,
    mac_address TEXT NOT NULL,
    hostname TEXT NOT NULL,
    user_email TEXT NOT NULL,
    company_domain TEXT NOT NULL,
    product TEXT NOT NULL,
    version TEXT NOT NULL,
    license_status TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    PRIMARY KEY (run_id, raw_row_id),
    FOREIGN KEY (run_id) REFERENCES ingestion_runs(run_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS normalized_hosts (
    run_id TEXT NOT NULL,
    account_key TEXT NOT NULL,
    host_key TEXT NOT NULL,
    mac_address TEXT,
    company_domain TEXT NOT NULL,
    hostnames_json TEXT NOT NULL,
    products_json TEXT NOT NULL,
    versions_json TEXT NOT NULL,
    contact_emails_json TEXT NOT NULL,
    raw_event_count INTEGER NOT NULL,
    first_seen_at TEXT NOT NULL,
    latest_seen_at TEXT NOT NULL,
    is_stale INTEGER NOT NULL,
    has_ownership_conflict INTEGER NOT NULL,
    conflicting_domains_json TEXT NOT NULL,
    missing_mac INTEGER NOT NULL,
    PRIMARY KEY (run_id, account_key, host_key),
    FOREIGN KEY (run_id) REFERENCES ingestion_runs(run_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS qualified_cases (
    run_id TEXT NOT NULL,
    case_id TEXT NOT NULL,
    account_key TEXT NOT NULL,
    company_domain TEXT NOT NULL,
    bucket TEXT NOT NULL,
    distinct_host_count INTEGER NOT NULL,
    stale_host_count INTEGER NOT NULL,
    raw_event_count INTEGER NOT NULL,
    duplicate_pings_count INTEGER NOT NULL,
    products_json TEXT NOT NULL,
    versions_json TEXT NOT NULL,
    contact_emails_json TEXT NOT NULL,
    host_keys_json TEXT NOT NULL,
    latest_seen_at TEXT NOT NULL,
    reason_codes_json TEXT NOT NULL,
    evidence_summary TEXT NOT NULL,
    PRIMARY KEY (run_id, case_id),
    FOREIGN KEY (run_id) REFERENCES ingestion_runs(run_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS filtered_audit_log (
    run_id TEXT NOT NULL,
    raw_row_id INTEGER NOT NULL,
    source_file TEXT NOT NULL,
    row_number INTEGER NOT NULL,
    reason_code TEXT NOT NULL,
    detail TEXT NOT NULL,
    raw_payload_json TEXT NOT NULL,
    PRIMARY KEY (run_id, raw_row_id),
    FOREIGN KEY (run_id) REFERENCES ingestion_runs(run_id) ON DELETE CASCADE
);

CREATE VIEW IF NOT EXISTS v_qualified_cases AS
SELECT
    run_id,
    case_id,
    account_key,
    company_domain,
    bucket,
    distinct_host_count,
    stale_host_count,
    raw_event_count,
    duplicate_pings_count,
    products_json,
    versions_json,
    contact_emails_json,
    host_keys_json,
    latest_seen_at,
    reason_codes_json,
    evidence_summary
FROM qualified_cases
WHERE bucket = 'QUALIFIED'
ORDER BY distinct_host_count DESC, company_domain ASC;

CREATE VIEW IF NOT EXISTS v_review_queue AS
SELECT
    run_id,
    case_id,
    account_key,
    company_domain,
    bucket,
    distinct_host_count,
    stale_host_count,
    raw_event_count,
    duplicate_pings_count,
    products_json,
    versions_json,
    contact_emails_json,
    host_keys_json,
    latest_seen_at,
    reason_codes_json,
    evidence_summary
FROM qualified_cases
WHERE bucket = 'NEEDS_HUMAN_REVIEW'
ORDER BY distinct_host_count DESC, account_key ASC;

CREATE VIEW IF NOT EXISTS v_reason_code_breakdown AS
SELECT
    run_id,
    reason_code,
    COUNT(*) AS row_count
FROM filtered_audit_log
GROUP BY run_id, reason_code
ORDER BY run_id, reason_code;

CREATE VIEW IF NOT EXISTS v_audit_summary AS
SELECT
    r.run_id,
    r.as_of_date,
    r.stale_days,
    r.raw_rows_ingested,
    COALESCE(f.corrupt_rows_filtered, 0) AS corrupt_rows_filtered,
    COALESCE(f.duplicate_pings_collapsed, 0) AS duplicate_pings_collapsed,
    COALESCE(f.valid_license_rows_filtered, 0) AS valid_license_rows_filtered,
    r.host_version_rows_collapsed,
    r.distinct_hosts_identified,
    COALESCE(q.qualified_cases, 0) AS qualified_cases,
    COALESCE(q.qualified_hosts, 0) AS qualified_hosts,
    COALESCE(q.review_cases, 0) AS review_cases,
    COALESCE(q.review_hosts, 0) AS review_hosts,
    COALESCE(f.filtered_out_rows, 0) AS filtered_out_rows,
    r.created_at
FROM ingestion_runs r
LEFT JOIN (
    SELECT
        run_id,
        SUM(CASE WHEN reason_code = 'CORRUPT_ROW' THEN 1 ELSE 0 END) AS corrupt_rows_filtered,
        SUM(CASE WHEN reason_code = 'DUPLICATE_PING' THEN 1 ELSE 0 END) AS duplicate_pings_collapsed,
        SUM(CASE WHEN reason_code = 'VALID_LICENSE' THEN 1 ELSE 0 END) AS valid_license_rows_filtered,
        COUNT(*) AS filtered_out_rows
    FROM filtered_audit_log
    GROUP BY run_id
) f ON f.run_id = r.run_id
LEFT JOIN (
    SELECT
        run_id,
        SUM(CASE WHEN bucket = 'QUALIFIED' THEN 1 ELSE 0 END) AS qualified_cases,
        SUM(CASE WHEN bucket = 'QUALIFIED' THEN distinct_host_count ELSE 0 END) AS qualified_hosts,
        SUM(CASE WHEN bucket = 'NEEDS_HUMAN_REVIEW' THEN 1 ELSE 0 END) AS review_cases,
        SUM(CASE WHEN bucket = 'NEEDS_HUMAN_REVIEW' THEN distinct_host_count ELSE 0 END) AS review_hosts
    FROM qualified_cases
    GROUP BY run_id
) q ON q.run_id = r.run_id;
"""


def _decode_case_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "run_id": row["run_id"],
        "case_id": row["case_id"],
        "account_key": row["account_key"],
        "company_domain": row["company_domain"],
        "bucket": row["bucket"],
        "distinct_host_count": row["distinct_host_count"],
        "stale_host_count": row["stale_host_count"],
        "raw_event_count": row["raw_event_count"],
        "duplicate_pings_count": row["duplicate_pings_count"],
        "products": json.loads(row["products_json"]),
        "versions": json.loads(row["versions_json"]),
        "contact_emails": json.loads(row["contact_emails_json"]),
        "host_keys": json.loads(row["host_keys_json"]),
        "latest_seen_at": row["latest_seen_at"],
        "reason_codes": json.loads(row["reason_codes_json"]),
        "evidence_summary": row["evidence_summary"],
    }


class TelemetryDatabase:
    """SQLite database manager for telemetry runs, audit logs, and SQL views."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.db_path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON;")
        self.init_schema()

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        self.conn.close()

    def __enter__(self) -> TelemetryDatabase:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def init_schema(self) -> None:
        """Create tables and SQL views if they do not already exist."""
        self.conn.executescript(_SCHEMA_SQL)
        self.conn.commit()

    def save_run(self, result: PipelineResult) -> None:
        """Persist a full PipelineResult atomically inside a transaction."""
        summary = result.audit_summary
        created_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

        with self.conn:
            self.conn.execute(
                "DELETE FROM ingestion_runs WHERE run_id = ?",
                (result.run_id,),
            )
            self.conn.execute(
                """
                INSERT INTO ingestion_runs (
                    run_id, as_of_date, stale_days, raw_rows_ingested,
                    host_version_rows_collapsed, distinct_hosts_identified, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    result.run_id,
                    result.as_of_date,
                    result.stale_days,
                    summary.raw_rows_ingested,
                    summary.host_version_rows_collapsed,
                    summary.distinct_hosts_identified,
                    created_at,
                ),
            )

            self.conn.executemany(
                """
                INSERT INTO raw_events (
                    run_id, raw_row_id, source_file, row_number, mac_address,
                    hostname, user_email, company_domain, product, version,
                    license_status, last_seen_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        result.run_id,
                        r.raw_row_id,
                        r.source_file,
                        r.row_number,
                        r.mac_address,
                        r.hostname,
                        r.user_email,
                        r.company_domain,
                        r.product,
                        r.version,
                        r.license_status,
                        r.last_seen_at,
                    )
                    for r in result.raw_rows
                ],
            )

            self.conn.executemany(
                """
                INSERT INTO normalized_hosts (
                    run_id, account_key, host_key, mac_address, company_domain,
                    hostnames_json, products_json, versions_json, contact_emails_json,
                    raw_event_count, first_seen_at, latest_seen_at, is_stale,
                    has_ownership_conflict, conflicting_domains_json, missing_mac
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        result.run_id,
                        h.account_key,
                        h.host_key,
                        h.mac_address,
                        h.company_domain,
                        json.dumps(h.hostnames),
                        json.dumps(h.products),
                        json.dumps(h.versions),
                        json.dumps(h.contact_emails),
                        h.raw_event_count,
                        h.first_seen_at,
                        h.latest_seen_at,
                        1 if h.is_stale else 0,
                        1 if h.has_ownership_conflict else 0,
                        json.dumps(h.conflicting_domains),
                        1 if h.missing_mac else 0,
                    )
                    for h in result.normalized_hosts
                ],
            )

            self.conn.executemany(
                """
                INSERT INTO qualified_cases (
                    run_id, case_id, account_key, company_domain, bucket,
                    distinct_host_count, stale_host_count, raw_event_count,
                    duplicate_pings_count, products_json, versions_json,
                    contact_emails_json, host_keys_json, latest_seen_at,
                    reason_codes_json, evidence_summary
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        result.run_id,
                        c.case_id,
                        c.account_key,
                        c.company_domain,
                        c.bucket.value,
                        c.distinct_host_count,
                        c.stale_host_count,
                        c.raw_event_count,
                        c.duplicate_pings_count,
                        json.dumps(c.products),
                        json.dumps(c.versions),
                        json.dumps(c.contact_emails),
                        json.dumps(c.host_keys),
                        c.latest_seen_at,
                        json.dumps(c.reason_codes),
                        c.evidence_summary,
                    )
                    for c in result.cases
                ],
            )

            self.conn.executemany(
                """
                INSERT INTO filtered_audit_log (
                    run_id, raw_row_id, source_file, row_number,
                    reason_code, detail, raw_payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        result.run_id,
                        f.raw_row_id,
                        f.source_file,
                        f.row_number,
                        f.reason_code.value,
                        f.detail,
                        json.dumps(f.raw_payload),
                    )
                    for f in result.filtered_records
                ],
            )

    def get_latest_run_id(self) -> str | None:
        """Return the most recently saved run_id, or None if no runs exist."""
        row = self.conn.execute(
            "SELECT run_id FROM ingestion_runs ORDER BY rowid DESC LIMIT 1"
        ).fetchone()
        return str(row["run_id"]) if row is not None else None

    def _resolve_run_id(self, run_id: str | None) -> str:
        target = run_id or self.get_latest_run_id()
        if not target:
            raise ValueError("No ingestion runs found in database")
        return target

    def get_audit_summary(self, run_id: str | None = None) -> dict[str, Any]:
        """Fetch the reconciled audit summary and reason-code breakdowns from SQL views."""
        target = self._resolve_run_id(run_id)
        row = self.conn.execute(
            "SELECT * FROM v_audit_summary WHERE run_id = ?",
            (target,),
        ).fetchone()
        if row is None:
            raise ValueError(f"Run ID not found in database: {target}")

        filter_rows = self.conn.execute(
            "SELECT reason_code, row_count FROM v_reason_code_breakdown WHERE run_id = ?",
            (target,),
        ).fetchall()
        filter_reason_counts = {
            r["reason_code"]: int(r["row_count"]) for r in filter_rows
        }

        review_rows = self.conn.execute(
            "SELECT reason_codes_json FROM v_review_queue WHERE run_id = ?",
            (target,),
        ).fetchall()
        review_reason_counts: dict[str, int] = {}
        for rev in review_rows:
            for code in json.loads(rev["reason_codes_json"]):
                review_reason_counts[code] = review_reason_counts.get(code, 0) + 1

        return {
            "run_id": row["run_id"],
            "as_of_date": row["as_of_date"],
            "stale_days": int(row["stale_days"]),
            "raw_rows_ingested": int(row["raw_rows_ingested"]),
            "corrupt_rows_filtered": int(row["corrupt_rows_filtered"]),
            "duplicate_pings_collapsed": int(row["duplicate_pings_collapsed"]),
            "valid_license_rows_filtered": int(row["valid_license_rows_filtered"]),
            "host_version_rows_collapsed": int(row["host_version_rows_collapsed"]),
            "distinct_hosts_identified": int(row["distinct_hosts_identified"]),
            "qualified_cases": int(row["qualified_cases"]),
            "qualified_hosts": int(row["qualified_hosts"]),
            "review_cases": int(row["review_cases"]),
            "review_hosts": int(row["review_hosts"]),
            "filtered_out_rows": int(row["filtered_out_rows"]),
            "review_reason_counts": dict(sorted(review_reason_counts.items())),
            "filter_reason_counts": dict(sorted(filter_reason_counts.items())),
        }

    def get_qualified_cases(self, run_id: str | None = None) -> list[dict[str, Any]]:
        """Query QUALIFIED cases from v_qualified_cases."""
        target = self._resolve_run_id(run_id)
        rows = self.conn.execute(
            "SELECT * FROM v_qualified_cases WHERE run_id = ?",
            (target,),
        ).fetchall()
        return [_decode_case_row(row) for row in rows]

    def get_review_queue(self, run_id: str | None = None) -> list[dict[str, Any]]:
        """Query NEEDS_HUMAN_REVIEW cases from v_review_queue."""
        target = self._resolve_run_id(run_id)
        rows = self.conn.execute(
            "SELECT * FROM v_review_queue WHERE run_id = ?",
            (target,),
        ).fetchall()
        return [_decode_case_row(row) for row in rows]
