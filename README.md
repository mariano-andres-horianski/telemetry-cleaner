# Telemetry Deduplication & Case Qualifier

[![CI](https://github.com/mariano-andres-horianski/telemetry-cleaner/actions/workflows/ci.yml/badge.svg)](https://github.com/mariano-andres-horianski/telemetry-cleaner/actions/workflows/ci.yml)

A Python + SQLite CLI pipeline that transforms noisy software install-base telemetry (`CSV`, `JSON`, `JSONL`) into deduplicated, account-level compliance and outreach cases split into explicit qualification buckets.

## Why This Exists

Raw software telemetry overcounts actual usage and creates damaging false positives—for example, a **2-person architecture office appearing as 7 unlicensed rows** due to:
- Mixed MAC address formatting (`AA:BB:...`, `aa-bb-...`, `aabb.cc...`)
- Multiple installed product versions (`2021`, `2022`, `2024`) on the same workstation
- Duplicate ping events and missing contact emails
- Legacy unlicensed pings later superseded by a valid license

Instead of blindly flagging raw rows, this tool deduplicates physical hosts, resolves license state per host/product, isolates ambiguous cases with explicit audit reason codes, and stores every decision in SQLite.

## Architecture & Pipeline Flow

```
Raw CSV / JSON / JSONL
  │
  ▼
1. Normalize & Validate ───────► CORRUPT_ROW ──► filtered_audit_log
  │
  ▼
2. Exact Duplicate Collapse ───► DUPLICATE_PING ► filtered_audit_log
  │
  ▼
3. Host+Product License Check ─► VALID_LICENSE  ► filtered_audit_log
  │ (supersedes older unlicensed pings if valid ping >= unlicensed ping)
  ▼
4. MAC Conflict & Host Collapse (multiple versions on 1 MAC -> 1 NormalizedHost)
  │
  ▼
5. Account Qualification
   ├── Clean corporate account ──► QUALIFIED (qualified_cases.json / .csv)
   └── Ambiguous / flagged     ──► NEEDS_HUMAN_REVIEW (review_queue.json / .csv)
```

## Qualification Buckets & Reason Codes

| Bucket | Reason Code | Meaning |
| --- | --- | --- |
| `QUALIFIED` | *(none)* | Active unlicensed usage, valid corporate domain, deduplicated host count, clear contact email. |
| `NEEDS_HUMAN_REVIEW` | `STALE_TELEMETRY_180D` | All unlicensed hosts for the account were last seen more than 180 days before `--as-of`. |
| `NEEDS_HUMAN_REVIEW` | `MISSING_CONTACT_EMAIL` | No valid email address observed across the account's hosts. |
| `NEEDS_HUMAN_REVIEW` | `PERSONAL_EMAIL_DOMAIN` | Account uses a consumer domain (`gmail.com`, `outlook.com`, etc.) or has no corporate contact email. |
| `NEEDS_HUMAN_REVIEW` | `HOST_OWNERSHIP_CONFLICT` | Same physical MAC address appears under two or more corporate domains. |
| `NEEDS_HUMAN_REVIEW` | `MISSING_COMPANY_DOMAIN` | Corporate domain could not be determined from row or email. |
| `NEEDS_HUMAN_REVIEW` | `MISSING_MAC_ADDRESS` | Host identified only by hostname fallback because MAC was blank. |
| `FILTERED_OUT` | `VALID_LICENSE` | Valid/active license ping or earlier unlicensed ping superseded by a newer valid license. |
| `FILTERED_OUT` | `DUPLICATE_PING` | Exact duplicate telemetry ping after field normalization. |
| `FILTERED_OUT` | `CORRUPT_ROW` | Invalid MAC, invalid timestamp, unrecognized license status, or missing product/identifiers. |

## SQLite Schema & Audit Views

Every run writes atomically to SQLite (`ingestion_runs`, `raw_events`, `normalized_hosts`, `qualified_cases`, `filtered_audit_log`) and exposes SQL views:
- `v_audit_summary` — reconciled funnel counts per `run_id`
- `v_qualified_cases` — actionable `QUALIFIED` accounts ordered by `distinct_host_count`
- `v_review_queue` — `NEEDS_HUMAN_REVIEW` accounts with `reason_codes_json`
- `v_reason_code_breakdown` — row counts grouped by `reason_code`

## Quickstart

Install dependencies with `uv`:

```powershell
uv sync --python 3.13
```

Run the pipeline against the messy sample CSV dataset:

```powershell
uv run telemetry-qualifier run --input data/sample_telemetry.csv --output-dir output --db output/telemetry.db --as-of 2026-12-12
```

Inspect a stored run from SQLite views:

```powershell
uv run telemetry-qualifier audit --db output/telemetry.db
```

Run the test suite:

```powershell
uv run pytest -v
```

## Example Audit Output

```text
Telemetry Qualification Audit Summary (run-20261212T223528Z-066b22)
As-of Date: 2026-12-12  |  Stale Threshold: >180 days
----------------------------------------------------------------
Raw rows ingested               :    36
  - Corrupt rows filtered       :     4
  - Duplicate pings collapsed   :     2
  - Valid license rows filtered :     6
  - Host/version rows collapsed :     5
Distinct unlicensed hosts       :    18
----------------------------------------------------------------
QUALIFIED cases                 :     3 (7 distinct host(s))
NEEDS_HUMAN_REVIEW cases        :     9 (11 distinct host(s))
FILTERED_OUT audit rows         :    12
```
