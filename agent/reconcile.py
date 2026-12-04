import argparse
import json
from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

FIRST_PASS_JSONL = DATA / "first_pass_research_v2_consolidated_100_20261202.jsonl"
FIRST_PASS_CSV = DATA / "first_pass_research_v2.csv"
REVIEW_FILE = DATA / "manual_review_first5.csv"
EVIDENCE_FILE = DATA / "manual_evidence.csv"

OUTPUT_JSONL = DATA / "human_reviewed_research.jsonl"
OUTPUT_CSV = DATA / "human_reviewed_research.csv"
AUDIT_FILE = DATA / "reconciliation_audit.csv"

LIST_FIELDS = {
    "auth_methods",
    "api_types",
    "api_capabilities",
    "agent_skills",
    "blockers",
    "verification_notes",
}

BOOL_FIELDS = {"webhooks"}

ALLOWED_SOURCE_TYPES = {
    "official_docs",
    "official_pricing",
    "official_api_reference",
    "official_blog",
    "official_github",
    "community",
    "other",
}

SOURCE_TYPE_MAP = {
    "official_documentation": "official_api_reference",
    "official_docs": "official_docs",
    "official_pricing": "official_pricing",
    "official_api_reference": "official_api_reference",
    "official_blog": "official_blog",
    "official_github": "official_github",
    "community": "community",
    "other": "other",
}

ALLOWED_REVIEW_STATUSES = {
    "verified",
    "verified_with_scope",
    "verified_with_constraint",
    "corrected_false_positive",
    "verified_with_note",
    "corrected_availability",
    "needs_human",
}

BLOCKER_PATTERNS = {
    "auth_methods": ["Authentication method needs review."],
    "api_types": ["API type needs review."],
    "access_requirements": [
        "API credential access and pricing need direct verification."
    ],
    "webhooks": ["Webhook support not established."],
    "mcp_status": ["Official MCP implementation not established."],
}


def read_jsonl(path):
    records = []
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(
                    f"Invalid JSON in {path}, line {line_number}: {exc}"
                ) from exc
    return records


def parse_list(value):
    if isinstance(value, list):
        return value

    text = str(value).strip()
    if not text:
        return []

    # The review CSV uses semicolon-separated list values.
    separator = ";" if ";" in text else ","
    return [part.strip() for part in text.split(separator) if part.strip()]


def parse_value(value, field, original):
    if field in LIST_FIELDS:
        return parse_list(value)

    if field in BOOL_FIELDS:
        normalized = str(value).strip().lower()
        if normalized in {"true", "1", "yes"}:
            return True
        if normalized in {"false", "0", "no"}:
            return False
        if normalized in {"", "none", "nan"}:
            return None
        raise ValueError(
            f"Cannot parse boolean for {field}: {value!r}"
        )

    if original is None and str(value).strip().lower() in {
        "", "none", "nan"
    }:
        return None

    return str(value).strip()


def load_evidence():
    if not EVIDENCE_FILE.exists():
        raise FileNotFoundError(EVIDENCE_FILE)

    evidence_df = pd.read_csv(EVIDENCE_FILE).fillna("")
    required = {
        "app_name", "field_name", "url", "source_type",
        "snippet", "verified",
    }
    missing = required - set(evidence_df.columns)
    if missing:
        raise ValueError(
            f"Evidence ledger missing columns: {sorted(missing)}"
        )

    grouped = {}

    for _, row in evidence_df.iterrows():
        app = str(row["app_name"]).strip()
        field = str(row["field_name"]).strip()
        verified = str(row["verified"]).strip().lower() in {
            "true", "1", "yes"
        }

        if not app or not field:
            raise ValueError("Evidence row has an empty app or field.")
        if not row["url"].strip().startswith("https://"):
            raise ValueError(
                f"Evidence URL must use HTTPS: {row['url']}"
            )
        if len(row["snippet"].strip()) < 5:
            raise ValueError(
                f"Evidence snippet is too short: {app} | {field}"
            )
        if not verified:
            raise ValueError(
                f"Unverified evidence cannot be reconciled as verified: "
                f"{app} | {field}"
            )

        source_type = SOURCE_TYPE_MAP.get(
            str(row["source_type"]).strip(),
            "other",
        )
        if source_type not in ALLOWED_SOURCE_TYPES:
            source_type = "other"

        item = {
            "field_name": field,
            "url": row["url"].strip(),
            "snippet": row["snippet"].strip(),
            "source_type": source_type,
            "verified": True,
        }

        grouped.setdefault((app, field), []).append(item)

    return grouped


def remove_resolved_blockers(record, field, reviewed_value):
    """Remove a field blocker only when the reviewed value resolves it."""
    resolved = False

    if field in {"auth_methods", "api_types"}:
        resolved = (
            isinstance(reviewed_value, list)
            and any(
                str(value).strip().lower() not in {"", "unclear", "none"}
                for value in reviewed_value
            )
        )
    elif field == "mcp_status":
        resolved = str(reviewed_value).strip().lower() == "official"
    elif field == "webhooks":
        resolved = isinstance(reviewed_value, bool)
    elif field == "access_requirements":
        value = str(reviewed_value).strip().lower()
        # A product plan or trial alone is not API entitlement evidence.
        resolved = (
            "api access" in value
            and "plan" in value
            and "$" in value
            and ("month" in value or "per month" in value)
        )

    if not resolved:
        return

    patterns = BLOCKER_PATTERNS.get(field, [])
    blockers = record.get("blockers") or []
    record["blockers"] = [
        blocker for blocker in blockers
        if blocker not in patterns
    ]


def main():
    parser = argparse.ArgumentParser(
        description="Reconcile first-pass research with human reviews."
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="Write reviewed JSONL, CSV and audit outputs.",
    )
    args = parser.parse_args()

    records = read_jsonl(FIRST_PASS_JSONL)
    reviews = pd.read_csv(REVIEW_FILE).fillna("")
    evidence = load_evidence()

    if not records:
        raise ValueError("First-pass JSONL is empty.")

    by_app = {}
    for record in records:
        app = record.get("app_name")
        if not app or app in by_app:
            raise ValueError(
                f"Missing or duplicate app in first-pass data: {app}"
            )
        by_app[app] = record

    reviewed_records = {
        app: json.loads(json.dumps(record))
        for app, record in by_app.items()
    }

    audit_rows = []
    review_keys = set()

    for _, review in reviews.iterrows():
        app = str(review["app_name"]).strip()
        field = str(review["field_name"]).strip()
        status = str(review["review_status"]).strip()
        raw_value = review["human_review_value"]

        if status not in ALLOWED_REVIEW_STATUSES:
            raise ValueError(
                f"Unsupported review status: {status!r} for {app} | {field}"
            )

        if (app, field) in review_keys:
            raise ValueError(
                f"Duplicate review row: {app} | {field}"
            )
        review_keys.add((app, field))

        if app not in reviewed_records:
            raise ValueError(
                f"Review references unknown app: {app}"
            )

        record = reviewed_records[app]

        if field not in record:
            raise ValueError(
                f"Review references unknown field: {app} | {field}"
            )

        if status == "needs_human":
            continue

        original = record[field]
        parsed = parse_value(raw_value, field, original)

        record[field] = parsed
        record.setdefault("verification_notes", [])

        note = (
            f"Human review applied to {field}: {status}. "
            f"See manual review and evidence ledgers."
        )
        if note not in record["verification_notes"]:
            record["verification_notes"].append(note)

        remove_resolved_blockers(record, field, parsed)

        audit_rows.append({
            "app_name": app,
            "field_name": field,
            "automated_value": json.dumps(
                original, ensure_ascii=False
            ),
            "human_review_value": json.dumps(
                parsed, ensure_ascii=False
            ),
            "review_status": status,
            "review_reason": review["review_reason"],
        })

    evidence_count = 0

    for (app, field), items in evidence.items():
        if app not in reviewed_records:
            raise ValueError(
                f"Evidence references unknown app: {app}"
            )

        record = reviewed_records[app]

        # Evidence must support a field that has a corresponding review.
        if (app, field) not in review_keys:
            raise ValueError(
                f"Evidence has no matching manual review: {app} | {field}"
            )

        current = record.get("evidence") or []
        existing_keys = {
            (item.get("field_name"), item.get("url"), item.get("snippet"))
            for item in current
        }

        for item in items:
            key = (
                item["field_name"],
                item["url"],
                item["snippet"],
            )
            if key not in existing_keys:
                current.append(item)
                existing_keys.add(key)
                evidence_count += 1

        record["evidence"] = current

    # Only attached, verified official evidence resolves the
    # no-official-documentation blocker. Community and other sources
    # must not clear this blocker.
    official_source_types = {
        "official_docs",
        "official_pricing",
        "official_api_reference",
        "official_blog",
        "official_github",
    }

    for record in reviewed_records.values():
        has_verified_official_evidence = any(
            item.get("verified") is True
            and item.get("source_type") in official_source_types
            for item in (record.get("evidence") or [])
        )

        if has_verified_official_evidence:
            record["blockers"] = [
                blocker for blocker in (record.get("blockers") or [])
                if blocker != "No fetched official documentation."
            ]

    # Partial review is not equivalent to whole-record verification.
    for record in reviewed_records.values():
        record["needs_human"] = True
        record["verification_status"] = "needs_human"

    output_records = [
        reviewed_records[record["app_name"]]
        for record in records
    ]

    coverage_df = pd.read_csv(
        DATA / "first_pass_research_v2_consolidated_100_20261202.csv"
    ).fillna("")
    extraction_status = dict(zip(
        coverage_df["app_name"],
        coverage_df["extraction_status"],
    ))
    for record in output_records:
        record["extraction_status"] = extraction_status[record["app_name"]]

    audit_df = pd.DataFrame(audit_rows)

    print("===== RECONCILIATION DRY RUN =====")
    print("First-pass records:", len(records))
    print("Manual review rows:", len(reviews))
    print("Applied review rows:", len(audit_rows))
    print("Evidence ledger entries:", sum(len(v) for v in evidence.values()))
    print("New evidence attachments:", evidence_count)
    print("Reviewed records:", len(output_records))
    print("All records still require human review: Yes")

    print("\n===== CORRECTED FIELDS =====")
    reviewed_apps = sorted({
        row["app_name"] for row in audit_rows
    })
    for app in reviewed_apps:
        if app not in reviewed_records:
            continue
        record = reviewed_records[app]
        print(f"\n{app}")
        for field in [
            "auth_methods", "api_types", "webhooks",
            "self_serve_status", "pricing_floor",
            "access_requirements", "mcp_status",
        ]:
            print(f"  {field}: {record.get(field)}")
        print("  Evidence records:", len(record.get("evidence") or []))
        print("  Remaining blockers:", record.get("blockers"))

    if not args.write:
        print("\nDry run only. No files were written.")
        print("Use --write after reviewing this output.")
        return

    # Preserve the previous reviewed outputs before replacing them.
    for path in [OUTPUT_JSONL, OUTPUT_CSV, AUDIT_FILE]:
        if path.exists():
            backup = path.with_suffix(path.suffix + ".pre_reconcile.bak")
            if not backup.exists():
                backup.write_bytes(path.read_bytes())

    with OUTPUT_JSONL.open("w", encoding="utf-8") as handle:
        for record in output_records:
            handle.write(
                json.dumps(record, ensure_ascii=False) + "\n"
            )

    csv_rows = []
    for record in output_records:
        row = {}
        for key, value in record.items():
            if isinstance(value, list):
                row[key] = "; ".join(
                    json.dumps(item, ensure_ascii=False)
                    if isinstance(item, dict)
                    else str(item)
                    for item in value
                )
            elif isinstance(value, dict):
                row[key] = json.dumps(value, ensure_ascii=False)
            elif value is None:
                row[key] = ""
            else:
                row[key] = value
        csv_rows.append(row)

    pd.DataFrame(csv_rows).to_csv(OUTPUT_CSV, index=False)
    audit_df.to_csv(AUDIT_FILE, index=False)

    print("\n===== FILES WRITTEN =====")
    print(OUTPUT_JSONL)
    print(OUTPUT_CSV)
    print(AUDIT_FILE)


if __name__ == "__main__":
    main()
