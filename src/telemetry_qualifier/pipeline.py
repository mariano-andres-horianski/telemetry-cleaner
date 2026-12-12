"""Core deduplication, license resolution, and lead qualification pipeline."""

from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from datetime import datetime, timezone

from telemetry_qualifier.models import (
    AccountCase,
    AuditSummary,
    Bucket,
    FilteredRecord,
    NormalizedEvent,
    NormalizedHost,
    PipelineResult,
    RawTelemetryRow,
    ReasonCode,
)
from telemetry_qualifier.normalizer import PERSONAL_EMAIL_DOMAINS, normalize_row


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _normalize_as_of(as_of: datetime | None) -> datetime:
    if as_of is None:
        return _utc_now()
    if as_of.tzinfo is None:
        return as_of.replace(tzinfo=timezone.utc)
    return as_of.astimezone(timezone.utc)


def _build_evidence_summary(
    *,
    account_key: str,
    distinct_host_count: int,
    stale_host_count: int,
    active_host_count: int,
    raw_event_count: int,
    duplicate_pings_count: int,
    products: list[str],
    versions: list[str],
    latest_seen_at: str,
    reason_codes: list[str],
    conflicting_domains: list[str],
) -> str:
    collapsed_versions = max(0, raw_event_count - duplicate_pings_count - distinct_host_count)
    parts = [
        f"{raw_event_count} raw unlicensed event(s) for {account_key}",
        f"collapsed to {distinct_host_count} distinct host(s)",
    ]
    collapse_notes: list[str] = []
    if duplicate_pings_count:
        collapse_notes.append(f"{duplicate_pings_count} duplicate ping(s)")
    if collapsed_versions:
        collapse_notes.append(f"{collapsed_versions} host/version row(s)")
    if collapse_notes:
        parts.append(f"({', '.join(collapse_notes)} removed)")

    if active_host_count and stale_host_count:
        parts.append(f"[{active_host_count} active, {stale_host_count} stale excluded]")
    elif stale_host_count and not active_host_count:
        parts.append(f"[{stale_host_count} stale host(s)]")

    prod_str = ", ".join(products) if products else "unknown product"
    ver_str = ", ".join(versions) if versions else "unknown"
    parts.append(f"Products: {prod_str} (versions: {ver_str}); latest seen {latest_seen_at[:10]}.")

    if conflicting_domains:
        parts.append(
            f"MAC ownership conflict across domains: {', '.join(conflicting_domains)}."
        )
    if reason_codes:
        parts.append(f"Review reasons: {', '.join(reason_codes)}.")

    return " ".join(parts)


class TelemetryPipeline:
    """Transforms messy raw telemetry pings into deduplicated, bucketed cases."""

    def __init__(self, as_of: datetime | None = None, stale_days: int = 180) -> None:
        if stale_days < 0:
            raise ValueError("stale_days must be non-negative")
        self.as_of = _normalize_as_of(as_of)
        self.stale_days = stale_days

    def process(
        self,
        rows: list[RawTelemetryRow],
        run_id: str | None = None,
    ) -> PipelineResult:
        """Execute normalization, deduplication, license resolution, and qualification."""
        effective_run_id = (
            run_id
            or f"run-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:6]}"
        )
        raw_by_id = {row.raw_row_id: row for row in rows}
        filtered_records: list[FilteredRecord] = []

        # 1. Row validation & normalization
        valid_events: list[NormalizedEvent] = []
        for row in rows:
            event, error = normalize_row(row)
            if event is None:
                filtered_records.append(
                    FilteredRecord(
                        raw_row_id=row.raw_row_id,
                        source_file=row.source_file,
                        row_number=row.row_number,
                        reason_code=ReasonCode.CORRUPT_ROW,
                        detail=error or "Corrupt telemetry row",
                        raw_payload=row.to_payload_dict(),
                    )
                )
            else:
                valid_events.append(event)

        # 2. Exact duplicate ping detection
        seen_fingerprints: set[tuple[str, ...]] = set()
        unique_events: list[NormalizedEvent] = []
        duplicate_pings_by_account: Counter[str] = Counter()

        for ev in valid_events:
            fingerprint = (
                ev.host_key,
                ev.product.lower(),
                ev.version.lower(),
                ev.license_status,
                ev.last_seen_iso,
                ev.company_domain,
                ev.user_email or "",
            )
            if fingerprint in seen_fingerprints:
                raw_row = raw_by_id[ev.raw_row_id]
                filtered_records.append(
                    FilteredRecord(
                        raw_row_id=ev.raw_row_id,
                        source_file=ev.source_file,
                        row_number=ev.row_number,
                        reason_code=ReasonCode.DUPLICATE_PING,
                        detail=f"Exact duplicate ping for {ev.host_key} ({ev.product} {ev.version} at {ev.last_seen_iso})",
                        raw_payload=raw_row.to_payload_dict(),
                    )
                )
                duplicate_pings_by_account[ev.account_key] += 1
            else:
                seen_fingerprints.add(fingerprint)
                unique_events.append(ev)

        # 3. Host + Product license resolution
        host_product_groups: dict[tuple[str, str], list[NormalizedEvent]] = defaultdict(list)
        for ev in unique_events:
            host_product_groups[(ev.host_key, ev.product.lower())].append(ev)

        unlicensed_events: list[NormalizedEvent] = []
        for (_, _), group in host_product_groups.items():
            valid_group = [ev for ev in group if ev.license_category == "valid"]
            unlicensed_group = [ev for ev in group if ev.license_category == "unlicensed"]

            for ev in valid_group:
                raw_row = raw_by_id[ev.raw_row_id]
                filtered_records.append(
                    FilteredRecord(
                        raw_row_id=ev.raw_row_id,
                        source_file=ev.source_file,
                        row_number=ev.row_number,
                        reason_code=ReasonCode.VALID_LICENSE,
                        detail=f"Valid license status '{ev.license_status}' for {ev.product} on {ev.host_key}",
                        raw_payload=raw_row.to_payload_dict(),
                    )
                )

            if not unlicensed_group:
                continue

            if valid_group:
                latest_valid = max(valid_group, key=lambda e: e.last_seen_dt)
                latest_unlicensed = max(unlicensed_group, key=lambda e: e.last_seen_dt)
                if latest_valid.last_seen_dt >= latest_unlicensed.last_seen_dt:
                    for ev in unlicensed_group:
                        raw_row = raw_by_id[ev.raw_row_id]
                        filtered_records.append(
                            FilteredRecord(
                                raw_row_id=ev.raw_row_id,
                                source_file=ev.source_file,
                                row_number=ev.row_number,
                                reason_code=ReasonCode.VALID_LICENSE,
                                detail=(
                                    f"Superseded by valid license observed at {latest_valid.last_seen_iso} "
                                    f"for {ev.product} on {ev.host_key}"
                                ),
                                raw_payload=raw_row.to_payload_dict(),
                            )
                        )
                    continue

            unlicensed_events.extend(unlicensed_group)

        # 4. Host ownership conflict detection across corporate domains
        mac_domains: dict[str, set[str]] = defaultdict(set)
        for ev in unlicensed_events:
            if (
                ev.mac_address is not None
                and ev.company_domain
                and ev.company_domain not in PERSONAL_EMAIL_DOMAINS
            ):
                mac_domains[ev.mac_address].add(ev.company_domain)

        conflicted_macs: dict[str, list[str]] = {
            mac: sorted(domains)
            for mac, domains in mac_domains.items()
            if len(domains) >= 2
        }

        # 5. Physical host collapsing per (account_key, host_key)
        host_groups: dict[tuple[str, str], list[NormalizedEvent]] = defaultdict(list)
        for ev in unlicensed_events:
            host_groups[(ev.account_key, ev.host_key)].append(ev)

        normalized_hosts: list[NormalizedHost] = []
        host_version_rows_collapsed = 0

        for (account_key, host_key), events in sorted(host_groups.items()):
            host_version_rows_collapsed += max(0, len(events) - 1)
            events_sorted = sorted(events, key=lambda e: e.last_seen_dt)
            first_ev = events_sorted[0]
            latest_ev = events_sorted[-1]
            is_stale = (self.as_of - latest_ev.last_seen_dt).days > self.stale_days

            mac_address = latest_ev.mac_address
            conflicting = (
                conflicted_macs.get(mac_address, []) if mac_address is not None else []
            )

            normalized_hosts.append(
                NormalizedHost(
                    host_key=host_key,
                    mac_address=mac_address,
                    account_key=account_key,
                    company_domain=latest_ev.company_domain,
                    hostnames=sorted({ev.hostname for ev in events if ev.hostname}),
                    products=sorted({ev.product for ev in events}),
                    versions=sorted({ev.version for ev in events}),
                    contact_emails=sorted({ev.user_email for ev in events if ev.user_email}),
                    raw_event_count=len(events),
                    first_seen_at=first_ev.last_seen_iso,
                    latest_seen_at=latest_ev.last_seen_iso,
                    is_stale=is_stale,
                    has_ownership_conflict=bool(conflicting),
                    conflicting_domains=conflicting,
                    missing_mac=any(ev.missing_mac for ev in events),
                )
            )

        # 6. Account-level qualification into QUALIFIED vs NEEDS_HUMAN_REVIEW
        hosts_by_account: dict[str, list[NormalizedHost]] = defaultdict(list)
        for host in normalized_hosts:
            hosts_by_account[host.account_key].append(host)

        draft_cases: list[AccountCase] = []
        review_reason_counts: Counter[str] = Counter()

        for account_key, hosts in hosts_by_account.items():
            active_hosts = [h for h in hosts if not h.is_stale]
            stale_hosts = [h for h in hosts if h.is_stale]
            company_domain = next((h.company_domain for h in hosts if h.company_domain), "")

            all_emails = sorted({email for h in hosts for email in h.contact_emails})
            corporate_emails = [
                email
                for email in all_emails
                if email.split("@", 1)[1] not in PERSONAL_EMAIL_DOMAINS
            ]

            reasons: set[ReasonCode] = set()
            if not company_domain:
                reasons.add(ReasonCode.MISSING_COMPANY_DOMAIN)
            if company_domain in PERSONAL_EMAIL_DOMAINS or (
                all_emails and not corporate_emails
            ):
                reasons.add(ReasonCode.PERSONAL_EMAIL_DOMAIN)
            if not all_emails:
                reasons.add(ReasonCode.MISSING_CONTACT_EMAIL)
            if not active_hosts and stale_hosts:
                reasons.add(ReasonCode.STALE_TELEMETRY_180D)
            if any(h.has_ownership_conflict for h in hosts):
                reasons.add(ReasonCode.HOST_OWNERSHIP_CONFLICT)
            if any(h.missing_mac for h in hosts):
                reasons.add(ReasonCode.MISSING_MAC_ADDRESS)

            reason_codes = sorted(code.value for code in reasons)
            for code in reason_codes:
                review_reason_counts[code] += 1

            bucket = Bucket.QUALIFIED if not reason_codes else Bucket.NEEDS_HUMAN_REVIEW
            distinct_host_count = len(active_hosts) if active_hosts else len(stale_hosts)
            dup_count = duplicate_pings_by_account.get(account_key, 0)
            raw_event_count = sum(h.raw_event_count for h in hosts) + dup_count

            products = sorted({prod for h in hosts for prod in h.products})
            versions = sorted({ver for h in hosts for ver in h.versions})
            host_keys = sorted(h.host_key for h in hosts)
            latest_seen_at = max(h.latest_seen_at for h in hosts)
            conflicting_domains = sorted(
                {dom for h in hosts for dom in h.conflicting_domains}
            )

            evidence_summary = _build_evidence_summary(
                account_key=account_key,
                distinct_host_count=distinct_host_count,
                stale_host_count=len(stale_hosts),
                active_host_count=len(active_hosts),
                raw_event_count=raw_event_count,
                duplicate_pings_count=dup_count,
                products=products,
                versions=versions,
                latest_seen_at=latest_seen_at,
                reason_codes=reason_codes,
                conflicting_domains=conflicting_domains,
            )

            draft_cases.append(
                AccountCase(
                    case_id="",
                    account_key=account_key,
                    company_domain=company_domain,
                    bucket=bucket,
                    distinct_host_count=distinct_host_count,
                    stale_host_count=len(stale_hosts),
                    raw_event_count=raw_event_count,
                    duplicate_pings_count=dup_count,
                    products=products,
                    versions=versions,
                    contact_emails=all_emails,
                    host_keys=host_keys,
                    latest_seen_at=latest_seen_at,
                    reason_codes=reason_codes,
                    evidence_summary=evidence_summary,
                )
            )

        # Deterministic ordering and case ID assignment
        draft_cases.sort(
            key=lambda c: (
                0 if c.bucket == Bucket.QUALIFIED else 1,
                -c.distinct_host_count,
                c.account_key,
            )
        )
        for idx, case in enumerate(draft_cases, start=1):
            case.case_id = f"CASE-{idx:03d}"

        filtered_records.sort(key=lambda r: r.raw_row_id)

        # 7. Audit summary computation
        filter_reason_counts = Counter(rec.reason_code.value for rec in filtered_records)
        qualified_list = [c for c in draft_cases if c.bucket == Bucket.QUALIFIED]
        review_list = [c for c in draft_cases if c.bucket == Bucket.NEEDS_HUMAN_REVIEW]
        distinct_hosts_identified = len({h.host_key for h in normalized_hosts})

        as_of_date = self.as_of.date().isoformat()
        audit_summary = AuditSummary(
            run_id=effective_run_id,
            as_of_date=as_of_date,
            stale_days=self.stale_days,
            raw_rows_ingested=len(rows),
            corrupt_rows_filtered=filter_reason_counts.get(ReasonCode.CORRUPT_ROW.value, 0),
            duplicate_pings_collapsed=filter_reason_counts.get(
                ReasonCode.DUPLICATE_PING.value, 0
            ),
            valid_license_rows_filtered=filter_reason_counts.get(
                ReasonCode.VALID_LICENSE.value, 0
            ),
            host_version_rows_collapsed=host_version_rows_collapsed,
            distinct_hosts_identified=distinct_hosts_identified,
            qualified_cases=len(qualified_list),
            qualified_hosts=sum(c.distinct_host_count for c in qualified_list),
            review_cases=len(review_list),
            review_hosts=sum(c.distinct_host_count for c in review_list),
            filtered_out_rows=len(filtered_records),
            review_reason_counts=dict(sorted(review_reason_counts.items())),
            filter_reason_counts=dict(sorted(filter_reason_counts.items())),
        )

        return PipelineResult(
            run_id=effective_run_id,
            as_of_date=as_of_date,
            stale_days=self.stale_days,
            raw_rows=rows,
            normalized_hosts=normalized_hosts,
            cases=draft_cases,
            filtered_records=filtered_records,
            audit_summary=audit_summary,
        )
