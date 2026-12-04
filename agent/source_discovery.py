import argparse
import csv
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from ddgs import DDGS

ROOT = Path(__file__).resolve().parent.parent
INPUT_FILE = ROOT / "data" / "research_queue.csv"
OUTPUT_FILE = ROOT / "data" / "source_candidates.csv"
FAILURE_FILE = ROOT / "data" / "search_failures.csv"
ATTEMPT_FILE = ROOT / "data" / "discovery_attempts.csv"

SEARCH_TYPES = {
    "auth_docs": "developer API authentication OAuth API key documentation",
    "api_reference": "official developer API reference REST GraphQL endpoints",
    "pricing_docs": "official API pricing developer access plans",
    "mcp_search": "official Model Context Protocol MCP server integration documentation",
    "webhooks": "official developer webhooks events subscriptions documentation",
}

CANDIDATE_FIELDS = [
    "app_name", "category", "document_type", "title",
    "url", "snippet", "source_type", "search_query",
    "expected_domain", "domain_match",
]

FAILURE_FIELDS = [
    "app_name", "document_type", "query", "error",
]

ATTEMPT_FIELDS = [
    "app_name", "document_type", "expected_domain",
    "query", "status", "candidate_count", "error", "attempted_at",
]


def get_domain(website_hint):
    if not website_hint:
        return ""

    value = website_hint.strip()
    if "://" not in value:
        value = "https://" + value

    host = urlparse(value).hostname or ""
    host = host.lower()

    return host[4:] if host.startswith("www.") else host


def belongs_to_domain(url, domain, app_name=""):
    if not url or not domain:
        return False

    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()

    if host.startswith("www."):
        host = host[4:]

    if app_name.strip().lower() == "sherlock":
        repo_path = parsed.path.rstrip("/")
        allowed_repos = (
            "/sherlock-project/sherlock",
            "/sherlock-project/api",
        )

        for repo in allowed_repos:
            if repo_path == repo:
                return host == "github.com"

            if repo_path.startswith(repo + "/"):
                remainder = repo_path[len(repo):]
                return (
                    host == "github.com"
                    and (
                        remainder.startswith("/blob/")
                        or remainder.startswith("/tree/")
                        or remainder.startswith("/releases")
                        or remainder.startswith("/wiki")
                    )
                )

        return False

    return host == domain or host.endswith("." + domain)


def search_with_retry(query, attempts=3):
    for attempt in range(1, attempts + 1):
        try:
            results = list(DDGS().text(query, max_results=5))
            return results, None
        except Exception as error:
            if attempt == attempts:
                return [], str(error)
            time.sleep(attempt * 2)

    return [], "Unknown search error"


def read_rows(path):
    if not path.exists():
        return []

    with path.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def write_rows(path, fields, rows):
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=fields,
            extrasaction="ignore",
        )
        writer.writeheader()
        writer.writerows(rows)


def save_attempts(rows):
    write_rows(ATTEMPT_FILE, ATTEMPT_FIELDS, rows)


def build_query(name, domain, doc_type):
    targeted = {
        ("linear", "auth_docs"):
            'site:linear.app/developers Linear API authentication OAuth personal API keys',
        ("linear", "api_reference"):
            'site:linear.app/developers Linear GraphQL API reference endpoint schema',
        ("linear", "pricing_docs"):
            'site:linear.app/pricing Linear plans pricing official',
        ("linear", "mcp_search"):
            'site:linear.app/docs/mcp Linear Model Context Protocol MCP server',
        ("linear", "webhooks"):
            'site:linear.app/developers/webhooks Linear API webhooks events payloads',

        ("ecwid", "auth_docs"):
            'site:api-docs.ecwid.com Ecwid API access token authentication authorization',
        ("ecwid", "api_reference"):
            'site:api-docs.ecwid.com Ecwid REST API endpoints products orders customers',
        ("ecwid", "pricing_docs"):
            'site:api-docs.ecwid.com Ecwid API access pricing limits developer plans',
        ("ecwid", "mcp_search"):
            'site:api-docs.ecwid.com Ecwid Model Context Protocol MCP server integration',
        ("ecwid", "webhooks"):
            'site:api-docs.ecwid.com Ecwid API webhooks events subscriptions',

        ("fanbasis", "auth_docs"):
            'site:dev-docs.fanbasis.com FanBasis API authentication API key token credentials',
        ("fanbasis", "api_reference"):
            'site:dev-docs.fanbasis.com FanBasis API reference endpoints requests responses',
        ("fanbasis", "pricing_docs"):
            'site:fanbasis.com FanBasis pricing fees plans developer API access',
        ("fanbasis", "mcp_search"):
            'site:fanbasis.com FanBasis Model Context Protocol MCP server integration',
        ("fanbasis", "webhooks"):
            'site:dev-docs.fanbasis.com FanBasis API webhooks events callbacks subscriptions',

        ("sherlock", "auth_docs"):
            'site:github.com/sherlock-project/sherlock authentication configuration environment variables',
        ("sherlock", "api_reference"):
            'site:github.com/sherlock-project/api API reference endpoints documentation',
        ("sherlock", "pricing_docs"):
            'site:github.com/sherlock-project/sherlock license pricing commercial use',
        ("sherlock", "mcp_search"):
            'site:github.com/sherlock-project/sherlock MCP Model Context Protocol',
        ("sherlock", "webhooks"):
            'site:github.com/sherlock-project/sherlock webhook events callbacks',
    }

    return targeted.get(
        (name.strip().lower(), doc_type),
        f'site:{domain} "{name}" {SEARCH_TYPES[doc_type]}',
    )


def discover_sources(limit=10, app_names=None, refresh=False):
    queue = read_rows(INPUT_FILE)
    candidates = read_rows(OUTPUT_FILE)
    failures = read_rows(FAILURE_FILE)
    attempts = read_rows(ATTEMPT_FILE)

    # Migrate existing candidate coverage into the tracking file.
    # This prevents the first 10 apps from being searched again.
    tracked = {
        (
            row["app_name"].strip().lower(),
            row["document_type"].strip().lower(),
        )
        for row in attempts
    }

    legacy_added = 0
    legacy_groups = {}

    for row in candidates:
        key = (
            row.get("app_name", "").strip().lower(),
            row.get("document_type", "").strip().lower(),
        )
        if key[0] and key[1]:
            legacy_groups.setdefault(key, []).append(row)

    for key, rows in legacy_groups.items():
        if key in tracked:
            continue

        attempts.append({
            "app_name": rows[0]["app_name"],
            "document_type": rows[0]["document_type"],
            "expected_domain": rows[0].get("expected_domain", ""),
            "query": rows[0].get("search_query", ""),
            "status": "legacy_candidates_found",
            "candidate_count": len(rows),
            "error": "",
            "attempted_at": "migrated_from_existing_candidates",
        })
        tracked.add(key)
        legacy_added += 1

    if legacy_added:
        save_attempts(attempts)
        print("Migrated existing app/document-type groups:", legacy_added)

    # The latest attempt determines whether a document type is complete.
    latest = {}
    for row in attempts:
        key = (
            row.get("app_name", "").strip().lower(),
            row.get("document_type", "").strip().lower(),
        )
        latest[key] = row

    pending_apps = []

    requested = {
        name.strip().lower()
        for name in (app_names or [])
    }

    for app in queue:
        name = app["app_name"].strip()
        domain = get_domain(app.get("website_hint", ""))

        if requested and name.lower() not in requested:
            continue

        if not domain:
            continue

        pending_types = []
        for doc_type in SEARCH_TYPES:
            key = (name.lower(), doc_type)
            previous = latest.get(key)

            if (
                not refresh
                and previous
                and previous.get("status") in (
                    "success",
                    "legacy_candidates_found",
                )
            ):
                continue

            # Failed or absent attempts remain eligible for retry.
            pending_types.append(doc_type)

        if pending_types:
            pending_apps.append((app, domain, pending_types))

    if limit is not None:
        pending_apps = pending_apps[:limit]

    print("\n===== DISCOVERY BATCH =====")
    print("Apps selected:", len(pending_apps))
    print("Existing candidate rows:", len(candidates))
    print("Tracked attempts:", len(attempts))

    if not pending_apps:
        print("No eligible undiscovered apps found.")
        return

    seen_candidates = {
        (
            row.get("app_name", "").strip().lower(),
            row.get("document_type", "").strip().lower(),
            row.get("url", "").strip().lower(),
        )
        for row in candidates
    }

    for app_index, (app, domain, pending_types) in enumerate(
        pending_apps, start=1
    ):
        name = app["app_name"].strip()

        print(
            f"\n[{app_index}/{len(pending_apps)}] "
            f"{name} | {domain} | "
            f"{len(pending_types)} document types"
        )

        for doc_type in pending_types:
            suffix = SEARCH_TYPES[doc_type]
            query = build_query(name, domain, doc_type)

            print(f"  {doc_type}...", end=" ", flush=True)

            items, error = search_with_retry(query)

            new_count = 0
            status = "failed" if error else "success"

            if not error:
                for item in items:
                    url = (item.get("href") or "").strip()
                    if not url:
                        continue

                    key = (name.lower(), doc_type, url.lower())
                    if key in seen_candidates:
                        continue

                    official_match = belongs_to_domain(url, domain, name)

                    candidates.append({
                        "app_name": name,
                        "category": app["category"],
                        "document_type": doc_type,
                        "title": item.get("title", ""),
                        "url": url,
                        "snippet": item.get("body", ""),
                        "source_type": (
                            "official_candidate"
                            if official_match
                            else "unverified_candidate"
                        ),
                        "search_query": query,
                        "expected_domain": domain,
                        "domain_match": official_match,
                    })

                    seen_candidates.add(key)
                    new_count += 1

            attempt = {
                "app_name": name,
                "document_type": doc_type,
                "expected_domain": domain,
                "query": query,
                "status": status,
                "candidate_count": new_count,
                "error": error or "",
                "attempted_at": datetime.now(
                    timezone.utc
                ).isoformat(),
            }

            attempts.append(attempt)

            if error:
                failures.append({
                    "app_name": name,
                    "document_type": doc_type,
                    "query": query,
                    "error": error,
                })
                print("FAILED")
            else:
                print(f"{new_count} new candidates")

            # Persist after each search so interrupted batches are recoverable.
            save_attempts(attempts)
            write_rows(OUTPUT_FILE, CANDIDATE_FIELDS, candidates)
            write_rows(
                FAILURE_FILE,
                FAILURE_FIELDS,
                failures,
            )

            time.sleep(0.7)

    print("\n===== DISCOVERY SUMMARY =====")
    print("Apps processed:", len(pending_apps))
    print("Total candidate rows:", len(candidates))
    print(
        "Official-domain candidates:",
        sum(
            str(row.get("domain_match", "")).lower()
            in ("true", "1")
            for row in candidates
        ),
    )
    print("Total recorded failures:", len(failures))
    print("Attempt log:", ATTEMPT_FILE)
    print("Candidates:", OUTPUT_FILE)
    print("Failures:", FAILURE_FILE)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--limit",
        type=int,
        default=10,
        help="Maximum number of apps to process in this batch",
    )
    parser.add_argument(
        "--apps",
        help="Comma-separated exact app names to process",
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="Rediscover all document types for selected apps",
    )
    args = parser.parse_args()

    app_names = (
        [name.strip() for name in args.apps.split(",") if name.strip()]
        if args.apps else None
    )

    discover_sources(
        limit=args.limit,
        app_names=app_names,
        refresh=args.refresh,
    )
