"""Data models and enums for telemetry deduplication and qualification."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
from enum import Enum
from typing import Any


class Bucket(str, Enum):
    """Qualification bucket assigned to accounts or filtered rows."""

    QUALIFIED = "QUALIFIED"
    NEEDS_HUMAN_REVIEW = "NEEDS_HUMAN_REVIEW"
    FILTERED_OUT = "FILTERED_OUT"


class ReasonCode(str, Enum):
    """Explicit reason codes explaining review routing or row filtering."""

    # Human review reasons
    STALE_TELEMETRY_180D = "STALE_TELEMETRY_180D"
    MISSING_CONTACT_EMAIL = "MISSING_CONTACT_EMAIL"
    PERSONAL_EMAIL_DOMAIN = "PERSONAL_EMAIL_DOMAIN"
    HOST_OWNERSHIP_CONFLICT = "HOST_OWNERSHIP_CONFLICT"
    MISSING_COMPANY_DOMAIN = "MISSING_COMPANY_DOMAIN"
    MISSING_MAC_ADDRESS = "MISSING_MAC_ADDRESS"

    # Filter-out audit reasons
    VALID_LICENSE = "VALID_LICENSE"
    DUPLICATE_PING = "DUPLICATE_PING"
    CORRUPT_ROW = "CORRUPT_ROW"


@dataclass(frozen=True, slots=True)
class RawTelemetryRow:
    """Single raw install or ping event ingested from CSV/JSON."""

    raw_row_id: int
    source_file: str
    row_number: int
    mac_address: str
    hostname: str
    user_email: str
    company_domain: str
    product: str
    version: str
    license_status: str
    last_seen_at: str

    def to_payload_dict(self) -> dict[str, str]:
        """Return the telemetry payload fields as a plain string dictionary."""
        return {
            "mac_address": self.mac_address,
            "hostname": self.hostname,
            "user_email": self.user_email,
            "company_domain": self.company_domain,
            "product": self.product,
            "version": self.version,
            "license_status": self.license_status,
            "last_seen_at": self.last_seen_at,
        }


@dataclass(frozen=True, slots=True)
class NormalizedEvent:
    """Validated and normalized telemetry ping ready for deduplication."""

    raw_row_id: int
    source_file: str
    row_number: int
    mac_address: str | None
    hostname: str
    user_email: str | None
    company_domain: str
    product: str
    version: str
    license_status: str
    license_category: str  # "valid" or "unlicensed"
    last_seen_dt: datetime
    last_seen_iso: str
    host_key: str
    account_key: str
    missing_mac: bool
    has_valid_email: bool
    is_personal_email: bool


@dataclass(frozen=True, slots=True)
class FilteredRecord:
    """Audit record for a raw row excluded from lead qualification."""

    raw_row_id: int
    source_file: str
    row_number: int
    reason_code: ReasonCode
    detail: str
    raw_payload: dict[str, str]

    def to_dict(self) -> dict[str, Any]:
        """Serialize filtered record to a JSON-friendly dictionary."""
        return {
            "raw_row_id": self.raw_row_id,
            "source_file": self.source_file,
            "row_number": self.row_number,
            "reason_code": self.reason_code.value,
            "detail": self.detail,
            "raw_payload": self.raw_payload,
        }


@dataclass(slots=True)
class NormalizedHost:
    """Deduplicated physical host collapsing multiple versions/pings."""

    host_key: str
    mac_address: str | None
    account_key: str
    company_domain: str
    hostnames: list[str]
    products: list[str]
    versions: list[str]
    contact_emails: list[str]
    raw_event_count: int
    first_seen_at: str
    latest_seen_at: str
    is_stale: bool
    has_ownership_conflict: bool
    conflicting_domains: list[str]
    missing_mac: bool

    def to_dict(self) -> dict[str, Any]:
        """Serialize normalized host to a JSON-friendly dictionary."""
        return asdict(self)


@dataclass(slots=True)
class AccountCase:
    """Account-level case assigned to QUALIFIED or NEEDS_HUMAN_REVIEW."""

    case_id: str
    account_key: str
    company_domain: str
    bucket: Bucket
    distinct_host_count: int
    stale_host_count: int
    raw_event_count: int
    duplicate_pings_count: int
    products: list[str]
    versions: list[str]
    contact_emails: list[str]
    host_keys: list[str]
    latest_seen_at: str
    reason_codes: list[str]
    evidence_summary: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize account case to a JSON-friendly dictionary."""
        data = asdict(self)
        data["bucket"] = self.bucket.value
        return data


@dataclass(slots=True)
class AuditSummary:
    """Run-level reconciliation counts across all funnel stages."""

    run_id: str
    as_of_date: str
    stale_days: int
    raw_rows_ingested: int
    corrupt_rows_filtered: int
    duplicate_pings_collapsed: int
    valid_license_rows_filtered: int
    host_version_rows_collapsed: int
    distinct_hosts_identified: int
    qualified_cases: int
    qualified_hosts: int
    review_cases: int
    review_hosts: int
    filtered_out_rows: int
    review_reason_counts: dict[str, int]
    filter_reason_counts: dict[str, int]

    def to_dict(self) -> dict[str, Any]:
        """Serialize audit summary to a JSON-friendly dictionary."""
        return asdict(self)


@dataclass(slots=True)
class PipelineResult:
    """Complete output of a single telemetry qualification pipeline run."""

    run_id: str
    as_of_date: str
    stale_days: int
    raw_rows: list[RawTelemetryRow]
    normalized_hosts: list[NormalizedHost]
    cases: list[AccountCase]
    filtered_records: list[FilteredRecord]
    audit_summary: AuditSummary

    @property
    def qualified_cases(self) -> list[AccountCase]:
        """Return only cases assigned to the QUALIFIED bucket."""
        return [c for c in self.cases if c.bucket == Bucket.QUALIFIED]

    @property
    def review_queue(self) -> list[AccountCase]:
        """Return only cases assigned to the NEEDS_HUMAN_REVIEW bucket."""
        return [c for c in self.cases if c.bucket == Bucket.NEEDS_HUMAN_REVIEW]
