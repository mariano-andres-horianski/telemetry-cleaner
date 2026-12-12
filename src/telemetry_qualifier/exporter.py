"""JSON, CSV, and human-readable CLI formatting exporters."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from telemetry_qualifier.models import (
    AccountCase,
    AuditSummary,
    FilteredRecord,
    PipelineResult,
)

_CASE_CSV_FIELDS = (
    "case_id",
    "account_key",
    "company_domain",
    "bucket",
    "distinct_host_count",
    "stale_host_count",
    "raw_event_count",
    "duplicate_pings_count",
    "products",
    "versions",
    "contact_emails",
    "host_keys",
    "latest_seen_at",
    "reason_codes",
    "evidence_summary",
)

_FILTERED_CSV_FIELDS = (
    "raw_row_id",
    "source_file",
    "row_number",
    "reason_code",
    "detail",
    "mac_address",
    "hostname",
    "user_email",
    "company_domain",
    "product",
    "version",
    "license_status",
    "last_seen_at",
)


def _write_json(path: Path, payload: Any) -> None:
    with path.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2)
        handle.write("\n")


def _write_cases_csv(path: Path, cases: list[AccountCase]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=_CASE_CSV_FIELDS)
        writer.writeheader()
        for case in cases:
            writer.writerow(
                {
                    "case_id": case.case_id,
                    "account_key": case.account_key,
                    "company_domain": case.company_domain,
                    "bucket": case.bucket.value,
                    "distinct_host_count": case.distinct_host_count,
                    "stale_host_count": case.stale_host_count,
                    "raw_event_count": case.raw_event_count,
                    "duplicate_pings_count": case.duplicate_pings_count,
                    "products": "; ".join(case.products),
                    "versions": "; ".join(case.versions),
                    "contact_emails": "; ".join(case.contact_emails),
                    "host_keys": "; ".join(case.host_keys),
                    "latest_seen_at": case.latest_seen_at,
                    "reason_codes": "; ".join(case.reason_codes),
                    "evidence_summary": case.evidence_summary,
                }
            )


def _write_filtered_csv(path: Path, records: list[FilteredRecord]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=_FILTERED_CSV_FIELDS)
        writer.writeheader()
        for rec in records:
            payload = rec.raw_payload
            writer.writerow(
                {
                    "raw_row_id": rec.raw_row_id,
                    "source_file": rec.source_file,
                    "row_number": rec.row_number,
                    "reason_code": rec.reason_code.value,
                    "detail": rec.detail,
                    "mac_address": payload.get("mac_address", ""),
                    "hostname": payload.get("hostname", ""),
                    "user_email": payload.get("user_email", ""),
                    "company_domain": payload.get("company_domain", ""),
                    "product": payload.get("product", ""),
                    "version": payload.get("version", ""),
                    "license_status": payload.get("license_status", ""),
                    "last_seen_at": payload.get("last_seen_at", ""),
                }
            )


def export_outputs(result: PipelineResult, output_dir: Path) -> dict[str, Path]:
    """Write qualified cases, review queue, filtered audit log, and summary files."""
    output_dir.mkdir(parents=True, exist_ok=True)

    qualified = result.qualified_cases
    review = result.review_queue
    filtered = result.filtered_records

    paths = {
        "qualified_json": output_dir / "qualified_cases.json",
        "qualified_csv": output_dir / "qualified_cases.csv",
        "review_json": output_dir / "review_queue.json",
        "review_csv": output_dir / "review_queue.csv",
        "filtered_json": output_dir / "filtered_out.json",
        "filtered_csv": output_dir / "filtered_out.csv",
        "audit_summary_json": output_dir / "audit_summary.json",
    }

    _write_json(paths["qualified_json"], [c.to_dict() for c in qualified])
    _write_cases_csv(paths["qualified_csv"], qualified)

    _write_json(paths["review_json"], [c.to_dict() for c in review])
    _write_cases_csv(paths["review_csv"], review)

    _write_json(paths["filtered_json"], [r.to_dict() for r in filtered])
    _write_filtered_csv(paths["filtered_csv"], filtered)

    _write_json(paths["audit_summary_json"], result.audit_summary.to_dict())
    return paths


def format_audit_summary(summary: dict[str, Any] | AuditSummary) -> str:
    """Format an audit summary dictionary or dataclass into a readable CLI report."""
    data = summary.to_dict() if isinstance(summary, AuditSummary) else summary
    lines = [
        f"Telemetry Qualification Audit Summary ({data['run_id']})",
        f"As-of Date: {data['as_of_date']}  |  Stale Threshold: >{data['stale_days']} days",
        "-" * 64,
        f"Raw rows ingested               : {data['raw_rows_ingested']:>5}",
        f"  - Corrupt rows filtered       : {data['corrupt_rows_filtered']:>5}",
        f"  - Duplicate pings collapsed   : {data['duplicate_pings_collapsed']:>5}",
        f"  - Valid license rows filtered : {data['valid_license_rows_filtered']:>5}",
        f"  - Host/version rows collapsed : {data['host_version_rows_collapsed']:>5}",
        f"Distinct unlicensed hosts       : {data['distinct_hosts_identified']:>5}",
        "-" * 64,
        f"QUALIFIED cases                 : {data['qualified_cases']:>5} ({data['qualified_hosts']} distinct host(s))",
        f"NEEDS_HUMAN_REVIEW cases        : {data['review_cases']:>5} ({data['review_hosts']} distinct host(s))",
        f"FILTERED_OUT audit rows         : {data['filtered_out_rows']:>5}",
    ]

    review_reasons = data.get("review_reason_counts") or {}
    if review_reasons:
        lines.append("-" * 64)
        lines.append("Review Reason Breakdown:")
        for code, count in review_reasons.items():
            lines.append(f"  {code:<30}: {count:>5}")

    filter_reasons = data.get("filter_reason_counts") or {}
    if filter_reasons:
        lines.append("-" * 64)
        lines.append("Filtered Audit Breakdown:")
        for code, count in filter_reasons.items():
            lines.append(f"  {code:<30}: {count:>5}")

    return "\n".join(lines)
