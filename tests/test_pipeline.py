"""Tests for deduplication, license resolution, conflict detection, and qualification."""

from __future__ import annotations

from telemetry_qualifier.models import Bucket, ReasonCode
from telemetry_qualifier.pipeline import TelemetryPipeline
from tests.conftest import make_row


def test_two_person_office_seven_rows_collapses_to_two_hosts(
    pipeline: TelemetryPipeline,
) -> None:
    rows = [
        make_row(
            1,
            mac_address="AA:BB:CC:11:22:33",
            hostname="ATELIER-WS01",
            user_email="lucas@atelier-norte.com",
            company_domain="atelier-norte.com",
            version="2021",
            last_seen_at="2026-09-10T10:15:00Z",
        ),
        make_row(
            2,
            mac_address="aa-bb-cc-11-22-33",
            hostname="atelier-ws01",
            user_email="lucas@atelier-norte.com",
            company_domain="https://www.Atelier-Norte.com",
            version="2022",
            license_status="cracked",
            last_seen_at="2026-10-12T14:20:00Z",
        ),
        make_row(
            3,
            mac_address="AA:BB:CC:11:22:33",
            hostname="atelier-ws01",
            user_email="",
            company_domain="atelier-norte.com",
            version="2024",
            last_seen_at="2026-11-28T09:00:00Z",
        ),
        make_row(
            4,
            mac_address="aabb.cc11.2244",
            hostname="ATELIER-WS02",
            user_email="sofia@atelier-norte.com",
            company_domain="atelier-norte.com",
            version="2023",
            license_status="pirated",
            last_seen_at="2026-10-01T11:30:00Z",
        ),
        make_row(
            5,
            mac_address="AA:BB:CC:11:22:44",
            hostname="atelier-ws02",
            user_email="sofia@atelier-norte.com",
            company_domain="atelier-norte.com",
            version="2024",
            last_seen_at="2026-11-30T16:45:00Z",
        ),
        make_row(
            6,
            mac_address="aa-bb-cc-11-22-44",
            hostname="ATELIER-WS02",
            user_email="SOFIA@ATELIER-NORTE.COM",
            company_domain="www.atelier-norte.com",
            version="2024",
            last_seen_at="2026-11-30T16:45:00Z",
        ),
        make_row(
            7,
            mac_address="AA:BB:CC:11:22:44",
            hostname="atelier-ws02",
            user_email="sofia@atelier-norte.com",
            company_domain="atelier-norte.com",
            product="V-Ray",
            version="6.1",
            last_seen_at="2026-11-30T17:00:00Z",
        ),
    ]

    result = pipeline.process(rows)
    assert len(result.qualified_cases) == 1
    assert len(result.review_queue) == 0

    case = result.qualified_cases[0]
    assert case.bucket == Bucket.QUALIFIED
    assert case.company_domain == "atelier-norte.com"
    assert case.distinct_host_count == 2
    assert case.duplicate_pings_count == 1
    assert case.raw_event_count == 7
    assert result.audit_summary.duplicate_pings_collapsed == 1
    assert result.audit_summary.host_version_rows_collapsed == 4


def test_valid_license_supersedes_older_unlicensed_ping_same_product(
    pipeline: TelemetryPipeline,
) -> None:
    rows = [
        make_row(
            1,
            mac_address="22:33:44:55:66:01",
            company_domain="solstice-arch.co",
            user_email="admin@solstice-arch.co",
            product="SketchUp Pro",
            version="2023",
            license_status="unlicensed",
            last_seen_at="2025-11-10T10:00:00Z",
        ),
        make_row(
            2,
            mac_address="22:33:44:55:66:01",
            company_domain="solstice-arch.co",
            user_email="admin@solstice-arch.co",
            product="SketchUp Pro",
            version="2025",
            license_status="active",
            last_seen_at="2026-10-05T10:00:00Z",
        ),
    ]

    result = pipeline.process(rows)
    assert result.cases == []
    assert len(result.filtered_records) == 2
    assert all(
        rec.reason_code == ReasonCode.VALID_LICENSE for rec in result.filtered_records
    )


def test_valid_license_on_product_a_does_not_suppress_unlicensed_product_b(
    pipeline: TelemetryPipeline,
) -> None:
    rows = [
        make_row(
            1,
            mac_address="22:33:44:55:66:01",
            company_domain="solstice-arch.co",
            user_email="admin@solstice-arch.co",
            product="SketchUp Pro",
            license_status="licensed",
            last_seen_at="2026-12-01T10:00:00Z",
        ),
        make_row(
            2,
            mac_address="22:33:44:55:66:01",
            company_domain="solstice-arch.co",
            user_email="admin@solstice-arch.co",
            product="V-Ray",
            license_status="unlicensed",
            last_seen_at="2026-12-01T10:00:00Z",
        ),
    ]

    result = pipeline.process(rows)
    assert len(result.qualified_cases) == 1
    assert result.qualified_cases[0].products == ["V-Ray"]
    assert result.audit_summary.valid_license_rows_filtered == 1


def test_stale_telemetry_routes_to_human_review(pipeline: TelemetryPipeline) -> None:
    rows = [
        make_row(
            1,
            mac_address="33:44:55:66:77:01",
            company_domain="oldforge-studio.com",
            user_email="design@oldforge-studio.com",
            last_seen_at="2026-03-10T09:00:00Z",
        )
    ]

    result = pipeline.process(rows)
    assert len(result.review_queue) == 1
    assert result.review_queue[0].reason_codes == [ReasonCode.STALE_TELEMETRY_180D.value]


def test_mixed_active_and_stale_hosts_qualify_with_active_count(
    pipeline: TelemetryPipeline,
) -> None:
    rows = [
        make_row(
            1,
            mac_address="88:99:AA:BB:CC:01",
            company_domain="nordic-draft.se",
            user_email="it@nordic-draft.se",
            last_seen_at="2026-11-27T09:00:00Z",
        ),
        make_row(
            2,
            mac_address="88:99:AA:BB:CC:02",
            company_domain="nordic-draft.se",
            user_email="it@nordic-draft.se",
            last_seen_at="2026-11-28T09:00:00Z",
        ),
        make_row(
            3,
            mac_address="88:99:AA:BB:CC:03",
            company_domain="nordic-draft.se",
            user_email="it@nordic-draft.se",
            last_seen_at="2026-02-01T09:00:00Z",
        ),
    ]

    result = pipeline.process(rows)
    assert len(result.qualified_cases) == 1
    case = result.qualified_cases[0]
    assert case.distinct_host_count == 2
    assert case.stale_host_count == 1


def test_missing_contact_email_routes_to_human_review(
    pipeline: TelemetryPipeline,
) -> None:
    rows = [
        make_row(
            1,
            mac_address="44:55:66:77:88:01",
            company_domain="ghostworks-cad.com",
            user_email="",
        )
    ]

    result = pipeline.process(rows)
    assert len(result.review_queue) == 1
    assert result.review_queue[0].reason_codes == [ReasonCode.MISSING_CONTACT_EMAIL.value]


def test_personal_email_domains_stay_isolated_and_route_to_review(
    pipeline: TelemetryPipeline,
) -> None:
    rows = [
        make_row(
            1,
            mac_address="55:66:77:88:99:01",
            company_domain="",
            user_email="marcos.design@gmail.com",
        ),
        make_row(
            2,
            mac_address="55:66:77:88:99:02",
            company_domain="",
            user_email="other.user@gmail.com",
        ),
        make_row(
            3,
            mac_address="55:66:77:88:99:03",
            company_domain="smallshop-3d.com",
            user_email="owner@outlook.com",
        ),
    ]

    result = pipeline.process(rows)
    assert len(result.qualified_cases) == 0
    assert len(result.review_queue) == 3
    for case in result.review_queue:
        assert case.reason_codes == [ReasonCode.PERSONAL_EMAIL_DOMAIN.value]


def test_host_ownership_conflict_flags_both_accounts(
    pipeline: TelemetryPipeline,
) -> None:
    rows = [
        make_row(
            1,
            mac_address="DE:AD:BE:EF:10:01",
            company_domain="alpha-builds.com",
            user_email="eng@alpha-builds.com",
            last_seen_at="2026-11-12T10:00:00Z",
        ),
        make_row(
            2,
            mac_address="de-ad-be-ef-10-01",
            company_domain="beta-interiors.com",
            user_email="studio@beta-interiors.com",
            last_seen_at="2026-11-24T10:00:00Z",
        ),
    ]

    result = pipeline.process(rows)
    assert len(result.qualified_cases) == 0
    assert len(result.review_queue) == 2
    assert {c.company_domain for c in result.review_queue} == {
        "alpha-builds.com",
        "beta-interiors.com",
    }
    for case in result.review_queue:
        assert case.reason_codes == [ReasonCode.HOST_OWNERSHIP_CONFLICT.value]
    assert result.audit_summary.distinct_hosts_identified == 1


def test_missing_mac_with_hostname_routes_to_review(
    pipeline: TelemetryPipeline,
) -> None:
    rows = [
        make_row(
            1,
            mac_address="",
            hostname="nomac-ws-01",
            company_domain="nomac-design.com",
            user_email="lead@nomac-design.com",
        )
    ]

    result = pipeline.process(rows)
    assert len(result.review_queue) == 1
    assert result.review_queue[0].reason_codes == [ReasonCode.MISSING_MAC_ADDRESS.value]


def test_multiple_reason_codes_accumulate_together(
    pipeline: TelemetryPipeline,
) -> None:
    rows = [
        make_row(
            1,
            mac_address="66:77:88:99:AA:01",
            company_domain="dormant-labs.org",
            user_email="",
            last_seen_at="2026-05-01T08:00:00Z",
        )
    ]

    result = pipeline.process(rows)
    assert len(result.review_queue) == 1
    assert result.review_queue[0].reason_codes == [
        ReasonCode.MISSING_CONTACT_EMAIL.value,
        ReasonCode.STALE_TELEMETRY_180D.value,
    ]


def test_corrupt_rows_filtered_with_audit_reason(pipeline: TelemetryPipeline) -> None:
    rows = [
        make_row(1, mac_address="ZZ:ZZ:ZZ:ZZ:ZZ:ZZ"),
        make_row(2, last_seen_at="not-a-date"),
        make_row(3, mac_address="", hostname=""),
        make_row(4, license_status="maybe_demo"),
    ]

    result = pipeline.process(rows)
    assert result.cases == []
    assert result.audit_summary.corrupt_rows_filtered == 4
    assert all(r.reason_code == ReasonCode.CORRUPT_ROW for r in result.filtered_records)
