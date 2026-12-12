"""Shared pytest fixtures and row builder helpers."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from telemetry_qualifier.models import RawTelemetryRow
from telemetry_qualifier.pipeline import TelemetryPipeline


@pytest.fixture
def as_of_utc() -> datetime:
    """Fixed reference timestamp matching the sample dataset."""
    return datetime(2026, 12, 12, 0, 0, tzinfo=timezone.utc)


@pytest.fixture
def pipeline(as_of_utc: datetime) -> TelemetryPipeline:
    """Pipeline instance anchored to 2026-12-12 with 180-day stale threshold."""
    return TelemetryPipeline(as_of=as_of_utc, stale_days=180)


def make_row(
    raw_row_id: int,
    *,
    mac_address: str = "AA:BB:CC:DD:EE:01",
    hostname: str = "ws-01",
    user_email: str = "user@acme-arch.com",
    company_domain: str = "acme-arch.com",
    product: str = "SketchUp Pro",
    version: str = "2024",
    license_status: str = "unlicensed",
    last_seen_at: str = "2026-12-01T10:00:00Z",
    source_file: str = "test.csv",
    row_number: int | None = None,
) -> RawTelemetryRow:
    """Create a RawTelemetryRow with sensible defaults for unit tests."""
    return RawTelemetryRow(
        raw_row_id=raw_row_id,
        source_file=source_file,
        row_number=row_number or raw_row_id,
        mac_address=mac_address,
        hostname=hostname,
        user_email=user_email,
        company_domain=company_domain,
        product=product,
        version=version,
        license_status=license_status,
        last_seen_at=last_seen_at,
    )
