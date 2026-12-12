---
title: "Software Requirements Specification"
subtitle: "Telemetry Deduplication & Case Qualifier (telemetry-cleaner)"
author: "Mariano Andres Horianski"
date: "2026-12-12"
header-includes:
  - |
    ```{=typst}
    #show figure.where(kind: table): set block(breakable: true)
    #show figure.where(kind: table): set align(left)
    #show table.cell: set par(justify: false)
    #set table(
      inset: 5pt,
      stroke: (x: none, y: 0.4pt + luma(215)),
      fill: (_, y) => if y == 0 { luma(242) } else { none },
    )
    #show heading: set block(sticky: true)
    ```
---

# Introduction

## Purpose

This Software Requirements Specification (SRS) defines the functional, non-functional, and interface requirements for the **Telemetry Deduplication & Case Qualifier** (`telemetry-cleaner`), a Python and SQLite command-line application built as a portfolio project. The system ingests noisy, synthetic software install-base telemetry records and converts raw install/ping events into clean, deduplicated, account-level compliance and marketing leads separated into explicit qualification buckets.

## Scope

The system processes mock CSV, JSON, and JSONL telemetry datasets representing software installations across organizations. Raw telemetry frequently overstates license non-compliance—for example, a 2-person architecture office appearing as 7 unlicensed rows due to multiple software versions, inconsistent MAC formatting, duplicate pings, and missing contact emails. `telemetry-cleaner` normalizes fields, collapses duplicate pings and multi-version installs per physical host, resolves valid licenses, isolates ambiguous cases with explicit review reason codes, persists full audit trails to SQLite, and exports structured JSON/CSV deliverables.

## Definitions, Acronyms, and Abbreviations

| Term | Definition |
| :------------------------- | :------------------------------------------------------------------------- |
| `MAC` | Media Access Control address identifying a physical network interface (`aa:bb:cc:dd:ee:ff`). |
| `CLI` | Command-Line Interface (`telemetry-qualifier`). |
| `QUALIFIED` | Bucket for clean, high-confidence accounts with active unlicensed usage, valid corporate domain, contact email, and no review flags. |
| `NEEDS_HUMAN_REVIEW` | Bucket for ambiguous accounts deliberately held back from auto-approval with explicit `reason_codes`. |
| `FILTERED_OUT` | Bucket for excluded false-positive or invalid raw rows (`VALID_LICENSE`, `DUPLICATE_PING`, `CORRUPT_ROW`) logged for auditability. |
| `Reason Code` | Machine-readable identifier explaining why a row was filtered or an account was routed to human review. |
| `As-of Date` | Reference UTC date (`--as-of YYYY-MM-DD`) used to evaluate stale telemetry thresholds. |
| `Engagement Specialist` | Downstream compliance or marketing user who acts on `QUALIFIED` accounts. |

# Overall Description

## Product Perspective

`telemetry-cleaner` operates as a standalone, self-contained batch CLI pipeline (`src/telemetry_qualifier`). Rather than outputting row-for-row cleaned telemetry, it aggregates raw install pings through a multi-stage funnel into normalized physical hosts (`NormalizedHost`) and account-level cases (`AccountCase`), backed by a local SQLite database (`telemetry.db`) with relational audit views.

## User Roles

| Role | Primary Responsibilities and Interactions |
| :--------------------------- | :----------------------------------------------------------------------- |
| Compliance / Data Analyst | Runs `telemetry-qualifier run` and `audit`, inspects `review_queue` reason codes, and verifies funnel reconciliation counts. |
| Engagement Specialist | Consumes `qualified_cases.json` / `.csv` containing deduplicated host counts, contact emails, and evidence summaries for outreach. |
| Developer / Reviewer | Runs `pytest` and `ruff` locally or inspects GitHub Actions CI workflows and artifacts. |

## Operating Environment

- **Runtime**: Python `>= 3.11` using the Python standard library only (`csv`, `json`, `sqlite3`, `argparse`, `dataclasses`, `datetime`, `pathlib`, `enum`).
- **Package & Environment Management**: `uv` with `pyproject.toml` and `uv.lock`.
- **Platforms**: Cross-platform CLI verified on Windows (`win32`) and Linux (`ubuntu-latest` in GitHub Actions across Python `3.11`, `3.12`, `3.13`).
- **Storage**: Embedded SQLite 3 database with foreign-key enforcement (`PRAGMA foreign_keys = ON`).

## Constraints

- **Zero Runtime Dependencies**: Production code must not require third-party Python packages; only `pytest` and `ruff` are declared under development dependencies.
- **Deterministic Evaluation**: Stale-host classification must evaluate strictly against the configured `--as-of` UTC date and `--stale-days` threshold (default `180` days).
- **No Silent Drops**: Every ingested raw row must be traceable to either a `NormalizedHost` / `AccountCase` or an entry in `filtered_audit_log` with a `ReasonCode`.

# Functional Requirements

## Ingestion and Field Normalization

| ID | Priority | Requirement | Acceptance Criteria |
| :--------- | :--------- | :------------------------------------- | :----------------------------------------- |
| `FR-01` | Must | **Multi-format Telemetry Ingestion**: Load raw install/ping events from one or more `.csv`, `.json` (array or object with `records`/`events` list), or `.jsonl` files. | Headers/keys are trimmed and lowercased; missing or `null` fields coerce to `""`; sequential `raw_row_id` values start at `1` while preserving `source_file` and 1-based `row_number`. |
| `FR-02` | Must | **MAC Address Normalization & Validation**: Standardize non-empty MAC strings into lowercase colon-separated `aa:bb:cc:dd:ee:ff` form. | Separators (`:`, `-`, `.`, whitespace) are stripped; non-12-hex strings, `00:00:00:00:00:00`, and `FF:FF:FF:FF:FF:FF` fail validation; blank MACs return `None` without error. |
| `FR-03` | Must | **Domain, Email, Hostname, Timestamp & License Normalization**: Standardize all secondary telemetry fields into canonical forms. | Domains strip `http://`, `https://`, `www.`, and paths; emails validate and lowercase; naive ISO-8601 timestamps normalize to UTC; `license_status` maps to `"valid"` or `"unlicensed"`. |
| `FR-04` | Must | **Corrupt Row Filtering**: Reject malformed or unidentifiable raw rows before deduplication. | Rows missing `product`, missing both valid MAC and non-empty `hostname`, having invalid MAC/timestamp, or having unrecognized `license_status` emit `FilteredRecord(CORRUPT_ROW)`. |

## Deduplication, License Resolution, and Conflict Detection

| ID | Priority | Requirement | Acceptance Criteria |
| :--------- | :--------- | :------------------------------------- | :----------------------------------------- |
| `FR-05` | Must | **Exact Duplicate Ping Collapse**: Detect and filter identical normalized telemetry events. | Events matching `(host_key, product, version, license_status, last_seen_iso, company_domain, user_email)` after normalization emit `FilteredRecord(DUPLICATE_PING)` on repeat occurrences. |
| `FR-06` | Must | **Host & Product License Resolution**: Exclude licensed software and resolve historical upgrades per `(host_key, product)`. | All `"valid"` rows emit `VALID_LICENSE`; if `latest_valid >= latest_unlicensed` for the same `(host_key, product)`, earlier unlicensed rows emit `VALID_LICENSE` without suppressing other unlicensed products on that host. |
| `FR-07` | Must | **Physical Host Collapsing**: Collapse multiple versions, products, and timestamps on one physical machine into a single `NormalizedHost`. | Unlicensed events grouped by `(account_key, host_key)` produce 1 host record; `host_version_rows_collapsed` counts collapsed rows; hosts with `(as_of - latest_seen).days > stale_days` are marked `is_stale`. |
| `FR-08` | Must | **Host Ownership Conflict Detection**: Flag physical MAC addresses observed under multiple corporate domains. | Across remaining unlicensed events with valid MACs, any MAC associated with `>= 2` non-personal corporate domains marks affected `NormalizedHost` records with `has_ownership_conflict` and sorted `conflicting_domains`. |

## Account Qualification and Bucketing

| ID | Priority | Requirement | Acceptance Criteria |
| :--------- | :--------- | :------------------------------------- | :----------------------------------------- |
| `FR-09` | Must | **Account Grouping & Personal Email Isolation**: Group hosts by corporate domain while preventing unrelated consumer email users from merging. | Blank `company_domain` falls back to email domain; consumer domains (`gmail.com`, `outlook.com`, etc.) key accounts by `personal:<email>` rather than merging by domain. |
| `FR-10` | Must | **Multi-Reason Human Review Routing**: Accumulate all applicable review flags per account without short-circuiting. | Accounts receive sorted `ReasonCode` entries for `MISSING_COMPANY_DOMAIN`, `PERSONAL_EMAIL_DOMAIN`, `MISSING_CONTACT_EMAIL`, `STALE_TELEMETRY_180D` (all hosts stale), `HOST_OWNERSHIP_CONFLICT`, and `MISSING_MAC_ADDRESS`. |
| `FR-11` | Must | **Account Bucketing & Active Host Counting**: Assign accounts to `QUALIFIED` or `NEEDS_HUMAN_REVIEW` with accurate host counts. | Accounts with empty `reason_codes` become `QUALIFIED`; others become `NEEDS_HUMAN_REVIEW`. Mixed active + stale accounts qualify if clean and report active count in `distinct_host_count` alongside `stale_host_count`. |
| `FR-12` | Must | **Deterministic Case IDs & Evidence Summaries**: Generate reproducible identifiers and human-readable evidence explanations. | Cases sort deterministically by `(bucket, -distinct_host_count, account_key)`, receive `CASE-001`..`CASE-NNN`, and include `evidence_summary` citing raw events, duplicates/versions removed, products, and review reasons. |

## Persistence, Reporting, and CLI

| ID | Priority | Requirement | Acceptance Criteria |
| :--------- | :--------- | :------------------------------------- | :----------------------------------------- |
| `FR-13` | Must | **Atomic SQLite Persistence & Views**: Persist full run lineage and expose relational summary views. | `TelemetryDatabase.save_run` writes `ingestion_runs`, `raw_events`, `normalized_hosts`, `qualified_cases`, and `filtered_audit_log` atomically; views `v_audit_summary`, `v_qualified_cases`, `v_review_queue`, and `v_reason_code_breakdown` reconcile with pipeline totals. |
| `FR-14` | Must | **Structured Output Export**: Export actionable and audit deliverables to JSON and CSV files. | `export_outputs` writes `qualified_cases.{json,csv}`, `review_queue.{json,csv}`, `filtered_out.{json,csv}`, and `audit_summary.json` with list fields joined by `"; "` in CSVs. |
| `FR-15` | Must | **CLI Subcommands (`run` and `audit`)**: Provide end-to-end execution and database inspection commands. | `telemetry-qualifier run` accepts `--input`, `--output-dir`, `--db`, `--as-of`, `--stale-days`; `telemetry-qualifier audit` queries `--db` (optional `--run-id`) and prints the formatted funnel summary. |

# Non-Functional Requirements

| ID | Category | Requirement | Verification Method |
| :---------- | :--------------- | :-------------------------------------- | :--------------------------------- |
| `NFR-01` | Determinism | Identical inputs with identical `--as-of` and `--stale-days` produce identical host counts, reason codes, and `CASE-NNN` ordering. | Unit and CLI tests using fixed `2026-12-12` reference timestamp. |
| `NFR-02` | Auditability | Zero ingested rows may disappear silently; every raw row is accounted for in `normalized_hosts` or `filtered_audit_log`. | Reconciliation assertions in `test_storage_and_views.py` against `v_audit_summary`. |
| `NFR-03` | Portability | Core runtime relies exclusively on Python `>= 3.11` standard library and bundled `sqlite3` on Linux and Windows. | `uv sync --frozen` and CI matrix on Python `3.11`, `3.12`, and `3.13`. |
| `NFR-04` | Code Quality | Source and tests pass automated linting (`ruff check`) and full test suite (`pytest`) before merge. | GitHub Actions `ci.yml` (`test` and `smoke-test` jobs). |
| `NFR-05` | Integrity | Database writes execute inside a single SQLite transaction with `PRAGMA foreign_keys = ON`. | `TelemetryDatabase.save_run` context manager transaction test. |
| `NFR-06` | Performance | Typical SMB/mid-market batch files (hundreds to thousands of rows) execute in under 1 second locally. | Observed execution of 40 tests + CLI runs completing in `< 1s`. |

# External Interfaces and Data Model

## CLI Interface

| Command | Arguments / Flags | Behavior |
| :--------------------- | :--------------------------------- | :------------------------------------------- |
| `telemetry-qualifier run` | `--input` (1+ paths, required), `--output-dir` (`output`), `--db` (`<output-dir>/telemetry.db`), `--as-of` (`YYYY-MM-DD`), `--stale-days` (`180`) | Ingests files, runs `TelemetryPipeline`, saves run to SQLite, exports 7 output files, prints audit funnel summary, returns `0`. |
| `telemetry-qualifier audit` | `--db` (required), `--run-id` (optional, defaults to latest) | Reads `v_audit_summary`, `v_reason_code_breakdown`, and `v_review_queue` from SQLite and prints formatted summary; returns `1` on missing DB/run. |

## Input Telemetry Schema

Each raw CSV row or JSON/JSONL object supplies the following 8 fields (missing or `null` values normalize to `""`):

| Field | Required / Fallback | Normalization Rule |
| :------------------- | :------------------------- | :----------------------------------------------------- |
| `mac_address` | Required unless `hostname` present | Lowercase `aa:bb:cc:dd:ee:ff`; blank allowed with `MISSING_MAC_ADDRESS`. |
| `hostname` | Required unless `mac_address` valid | Trimmed, lowercase; used in `host:<domain>:<hostname>` fallback key. |
| `user_email` | Optional (triggers review if missing) | Lowercased, regex-validated; personal domains trigger `PERSONAL_EMAIL_DOMAIN`. |
| `company_domain` | Optional (inferred from email if blank) | Lowercased; strips `http://`, `https://`, `www.`, and paths. |
| `product` | Required | Trimmed string; rows missing `product` fail as `CORRUPT_ROW`. |
| `version` | Optional (defaults to `"unknown"`) | Trimmed string; multiple versions on one host collapse together. |
| `license_status` | Required | Mapped to `"valid"` or `"unlicensed"`; unknown values fail as `CORRUPT_ROW`. |
| `last_seen_at` | Required | ISO-8601 string converted to UTC; unparseable dates fail as `CORRUPT_ROW`. |

## Exported Output Files

| Artifact | Format | Contents |
| :----------------------------- | :----------- | :--------------------------------------------------------- |
| `qualified_cases.{json,csv}` | JSON, CSV | Clean `QUALIFIED` accounts with `distinct_host_count`, `products`, `versions`, `contact_emails`, `host_keys`, and `evidence_summary`. |
| `review_queue.{json,csv}` | JSON, CSV | Ambiguous `NEEDS_HUMAN_REVIEW` accounts including sorted `reason_codes` and `evidence_summary`. |
| `filtered_out.{json,csv}` | JSON, CSV | Excluded raw rows (`VALID_LICENSE`, `DUPLICATE_PING`, `CORRUPT_ROW`) with `detail` and original `raw_payload`. |
| `audit_summary.json` | JSON | Funnel metrics (`raw_rows_ingested` down to `qualified_cases` / `review_cases`) and per-reason counts. |
| `telemetry.db` | SQLite 3 | Full relational persistence and SQL audit views across runs. |

## SQLite Relational Schema and Audit Views

- **Tables**:
  - `ingestion_runs`: Run metadata (`run_id`, `as_of_date`, `stale_days`, `raw_rows_ingested`, `host_version_rows_collapsed`, `distinct_hosts_identified`, `created_at`).
  - `raw_events`: Unmodified raw field values keyed by `(run_id, raw_row_id)`.
  - `normalized_hosts`: Deduplicated physical hosts keyed by `(run_id, account_key, host_key)`.
  - `qualified_cases`: Account-level `QUALIFIED` and `NEEDS_HUMAN_REVIEW` cases keyed by `(run_id, case_id)`.
  - `filtered_audit_log`: Excluded row audit log keyed by `(run_id, raw_row_id)`.
- **SQL Views**:
  - `v_audit_summary`: Dynamically aggregates `filtered_audit_log` and `qualified_cases` per `run_id`.
  - `v_qualified_cases`: Filtered view of `QUALIFIED` cases ordered by `distinct_host_count DESC, company_domain ASC`.
  - `v_review_queue`: Filtered view of `NEEDS_HUMAN_REVIEW` cases ordered by `distinct_host_count DESC, account_key ASC`.
  - `v_reason_code_breakdown`: Counts rows in `filtered_audit_log` grouped by `(run_id, reason_code)`.

# Open Questions, Assumptions, and Out of Scope

## Assumptions

- Input records are synthetic/mock datasets supplied offline in `.csv`, `.json`, or `.jsonl` formats.
- A default inactivity window of `> 180` days prior to `--as-of` indicates stale telemetry no longer safe for automated enforcement outreach.
- A valid license ping observed at or after the latest unlicensed ping for the same `(host_key, product)` indicates a legitimate upgrade or renewal and supersedes earlier unlicensed pings.
- Consumer email providers are identified via a curated `PERSONAL_EMAIL_DOMAINS` set (`gmail.com`, `outlook.com`, `yahoo.com`, `icloud.com`, `proton.me`, etc.).

## Open Questions

- **PostgreSQL Support**: Initial design discussions mentioned SQLite/PostgreSQL; the current implementation uses stdlib `sqlite3` for zero dependencies. Should a future milestone add an optional `psycopg` / PostgreSQL backend?
- **MAC Randomization & VMs**: Modern OS MAC randomization or cloned virtual machines could cause single-host fragmentation or false `HOST_OWNERSHIP_CONFLICT` alerts—should future versions weight `hostname` + OS UUIDs alongside MACs?
- **PII & Data Retention**: Storing raw `user_email` and `raw_events` indefinitely in `telemetry.db` may require hashing or retention pruning if real customer telemetry is ever ingested.
- **Downstream CRM Integration**: No target CRM field mapping (e.g., Salesforce or HubSpot) has been specified beyond the exported CSV/JSON schemas.

## Out of Scope

- Live endpoint telemetry collection agents or license-server verification APIs.
- Production PostgreSQL migrations or distributed database clustering.
- Web dashboard UI, REST API server, user authentication, or role-based access control.
- Automated email dispatch, marketing campaign execution, or CRM synchronization.
