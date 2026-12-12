"""Unit tests for field normalizers and row validation."""

from __future__ import annotations

from datetime import timezone

import pytest

from telemetry_qualifier.normalizer import (
    normalize_domain,
    normalize_email,
    normalize_license_status,
    normalize_mac,
    normalize_row,
    normalize_timestamp,
)
from tests.conftest import make_row


@pytest.mark.parametrize(
    ("raw_mac", "expected"),
    [
        ("AA:BB:CC:11:22:33", "aa:bb:cc:11:22:33"),
        ("aa-bb-cc-11-22-33", "aa:bb:cc:11:22:33"),
        ("aabb.cc11.2233", "aa:bb:cc:11:22:33"),
        ("  AA BB CC 11 22 33 ", "aa:bb:cc:11:22:33"),
    ],
)
def test_normalize_mac_variants(raw_mac: str, expected: str) -> None:
    mac, err = normalize_mac(raw_mac)
    assert mac == expected
    assert err is None


@pytest.mark.parametrize(
    "bad_mac",
    [
        "ZZ:ZZ:ZZ:ZZ:ZZ:ZZ",
        "AA:BB:CC:11:22",
        "00:00:00:00:00:00",
        "FF:FF:FF:FF:FF:FF",
    ],
)
def test_normalize_mac_rejects_invalid_and_placeholders(bad_mac: str) -> None:
    mac, err = normalize_mac(bad_mac)
    assert mac is None
    assert err is not None


def test_normalize_mac_empty_returns_none_without_error() -> None:
    mac, err = normalize_mac("   ")
    assert mac is None
    assert err is None


@pytest.mark.parametrize(
    ("raw_domain", "expected"),
    [
        ("https://www.Atelier-Norte.com/contact", "atelier-norte.com"),
        ("http://WWW.VERIDIAN-ENG.IO", "veridian-eng.io"),
        ("  solstice-arch.co/  ", "solstice-arch.co"),
        ("invalid domain", ""),
        ("", ""),
    ],
)
def test_normalize_domain(raw_domain: str, expected: str) -> None:
    assert normalize_domain(raw_domain) == expected


def test_normalize_email() -> None:
    email, domain = normalize_email("  SOFIA@Atelier-Norte.com ")
    assert email == "sofia@atelier-norte.com"
    assert domain == "atelier-norte.com"

    bad_email, bad_domain = normalize_email("not-an-email")
    assert bad_email is None
    assert bad_domain is None


def test_normalize_timestamp_handles_z_naive_and_offsets() -> None:
    dt_z, err_z = normalize_timestamp("2026-12-01T10:30:00Z")
    assert err_z is None
    assert dt_z is not None
    assert dt_z.tzinfo == timezone.utc

    dt_naive, err_naive = normalize_timestamp("2026-12-01 10:30:00")
    assert err_naive is None
    assert dt_naive is not None
    assert dt_naive == dt_z

    dt_offset, err_offset = normalize_timestamp("2026-12-01T07:30:00-03:00")
    assert err_offset is None
    assert dt_offset == dt_z

    bad_dt, bad_err = normalize_timestamp("not-a-date")
    assert bad_dt is None
    assert bad_err is not None


@pytest.mark.parametrize(
    ("raw_status", "expected_cat"),
    [
        ("licensed", "valid"),
        ("Active License", "valid"),
        ("PAID", "valid"),
        ("unlicensed", "unlicensed"),
        ("cracked", "unlicensed"),
        ("trial-expired", "unlicensed"),
    ],
)
def test_normalize_license_status(raw_status: str, expected_cat: str) -> None:
    cat, norm = normalize_license_status(raw_status)
    assert cat == expected_cat
    assert norm is not None


def test_normalize_row_infers_domain_and_isolates_personal_emails() -> None:
    ev1, err1 = normalize_row(
        make_row(1, user_email="alice@gmail.com", company_domain="")
    )
    ev2, err2 = normalize_row(
        make_row(2, mac_address="AA:BB:CC:DD:EE:02", user_email="bob@gmail.com", company_domain="")
    )
    assert err1 is None and ev1 is not None
    assert err2 is None and ev2 is not None
    assert ev1.company_domain == "gmail.com"
    assert ev1.is_personal_email is True
    assert ev1.account_key == "personal:alice@gmail.com"
    assert ev2.account_key == "personal:bob@gmail.com"
    assert ev1.account_key != ev2.account_key
