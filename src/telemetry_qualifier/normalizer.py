"""Field normalization and validation helpers for raw telemetry rows."""

from __future__ import annotations

import re
from datetime import datetime, timezone

from telemetry_qualifier.models import NormalizedEvent, RawTelemetryRow

PERSONAL_EMAIL_DOMAINS: frozenset[str] = frozenset(
    {
        "gmail.com",
        "googlemail.com",
        "yahoo.com",
        "outlook.com",
        "hotmail.com",
        "live.com",
        "msn.com",
        "icloud.com",
        "me.com",
        "aol.com",
        "proton.me",
        "protonmail.com",
        "gmx.com",
        "yandex.com",
        "zoho.com",
        "mail.com",
        "fastmail.com",
    }
)

VALID_LICENSE_STATUSES: frozenset[str] = frozenset(
    {"licensed", "valid", "valid_license", "active", "active_license", "paid"}
)

UNLICENSED_STATUSES: frozenset[str] = frozenset(
    {
        "unlicensed",
        "pirated",
        "cracked",
        "invalid",
        "expired",
        "tampered",
        "trial_expired",
        "unregistered",
    }
)

_HEX_12_RE = re.compile(r"^[0-9a-f]{12}$")
_DOMAIN_RE = re.compile(
    r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+$"
)
_EMAIL_RE = re.compile(r"^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}$")


def normalize_mac(raw: str) -> tuple[str | None, str | None]:
    """Normalize a MAC address into lowercase colon-separated form.

    Returns ``(canonical_mac, error_message)``. An empty input returns
    ``(None, None)`` so callers can fall back to hostname-based host keys.
    """
    cleaned = raw.strip().lower()
    if not cleaned:
        return None, None

    stripped = re.sub(r"[:\-. \t]", "", cleaned)
    if not _HEX_12_RE.match(stripped):
        return None, f"Invalid MAC address: {raw!r}"
    if stripped in {"000000000000", "ffffffffffff"}:
        return None, f"Invalid placeholder/broadcast MAC address: {raw!r}"

    canonical = ":".join(stripped[i : i + 2] for i in range(0, 12, 2))
    return canonical, None


def normalize_hostname(raw: str) -> str:
    """Standardize a machine hostname."""
    return raw.strip().lower()


def normalize_domain(raw: str) -> str:
    """Clean a company domain by stripping schemes, www prefixes, and paths."""
    cleaned = raw.strip().lower()
    if not cleaned:
        return ""

    for prefix in ("https://", "http://"):
        if cleaned.startswith(prefix):
            cleaned = cleaned[len(prefix) :]
            break

    cleaned = cleaned.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0].strip()
    if cleaned.startswith("www."):
        cleaned = cleaned[4:]

    if not _DOMAIN_RE.match(cleaned):
        return ""
    return cleaned


def normalize_email(raw: str) -> tuple[str | None, str | None]:
    """Validate and normalize an email address, returning ``(email, domain)``."""
    cleaned = raw.strip().lower()
    if not cleaned:
        return None, None
    if not _EMAIL_RE.match(cleaned):
        return None, None

    _, domain = cleaned.split("@", 1)
    if not _DOMAIN_RE.match(domain):
        return None, None
    return cleaned, domain


def normalize_timestamp(raw: str) -> tuple[datetime | None, str | None]:
    """Parse an ISO-8601 timestamp and normalize naive values to UTC."""
    cleaned = raw.strip()
    if not cleaned:
        return None, "Missing last_seen_at timestamp"

    candidate = cleaned[:-1] + "+00:00" if cleaned.endswith(("Z", "z")) else cleaned
    try:
        dt = datetime.fromisoformat(candidate)
    except ValueError:
        return None, f"Invalid timestamp: {raw!r}"

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt, None


def normalize_license_status(raw: str) -> tuple[str | None, str | None]:
    """Map raw license status to ``('valid' | 'unlicensed', normalized_status)``."""
    normalized = re.sub(r"[\s-]+", "_", raw.strip().lower())
    if not normalized:
        return None, "Missing license_status"
    if normalized in VALID_LICENSE_STATUSES:
        return "valid", normalized
    if normalized in UNLICENSED_STATUSES:
        return "unlicensed", normalized
    return None, f"Unrecognized license_status: {raw!r}"


def normalize_row(row: RawTelemetryRow) -> tuple[NormalizedEvent | None, str | None]:
    """Validate and normalize a raw telemetry row into a NormalizedEvent.

    Returns ``(NormalizedEvent, None)`` on success, or ``(None, error_detail)``
    when the row is corrupt and should be routed to ``CORRUPT_ROW``.
    """
    product = row.product.strip()
    if not product:
        return None, "Missing required product field"

    mac_address, mac_err = normalize_mac(row.mac_address)
    if mac_err is not None:
        return None, mac_err

    hostname = normalize_hostname(row.hostname)
    if mac_address is None and not hostname:
        return None, "Row missing both valid mac_address and hostname"

    last_seen_dt, ts_err = normalize_timestamp(row.last_seen_at)
    if ts_err is not None or last_seen_dt is None:
        return None, ts_err or "Invalid timestamp"

    license_category, license_status = normalize_license_status(row.license_status)
    if license_category is None or license_status is None:
        return None, license_status or "Invalid license_status"

    email, email_domain = normalize_email(row.user_email)
    company_domain = normalize_domain(row.company_domain)
    if not company_domain and email_domain:
        company_domain = email_domain

    missing_mac = mac_address is None
    if mac_address is not None:
        host_key = f"mac:{mac_address}"
    else:
        domain_tag = company_domain or "unknown"
        host_key = f"host:{domain_tag}:{hostname}"

    has_valid_email = email is not None
    is_personal_email = bool(email_domain and email_domain in PERSONAL_EMAIL_DOMAINS)

    if not company_domain:
        if has_valid_email and is_personal_email and email is not None:
            account_key = f"personal:{email}"
            company_domain = email_domain or ""
        else:
            account_key = f"unknown:{host_key}"
    elif company_domain in PERSONAL_EMAIL_DOMAINS:
        if email is not None:
            account_key = f"personal:{email}"
        else:
            account_key = f"personal:{company_domain}:{host_key}"
    else:
        account_key = company_domain

    version = row.version.strip() or "unknown"
    return (
        NormalizedEvent(
            raw_row_id=row.raw_row_id,
            source_file=row.source_file,
            row_number=row.row_number,
            mac_address=mac_address,
            hostname=hostname,
            user_email=email,
            company_domain=company_domain,
            product=product,
            version=version,
            license_status=license_status,
            license_category=license_category,
            last_seen_dt=last_seen_dt,
            last_seen_iso=last_seen_dt.isoformat().replace("+00:00", "Z"),
            host_key=host_key,
            account_key=account_key,
            missing_mac=missing_mac,
            has_valid_email=has_valid_email,
            is_personal_email=is_personal_email,
        ),
        None,
    )
