import csv
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent

INPUT_FILE = ROOT / "data" / "source_candidates.csv"
OUTPUT_FILE = ROOT / "data" / "verified_sources.csv"

RELEVANCE_TERMS = {
    "auth_docs": [
        "authentication", "oauth", "api key", "bearer",
        "access token", "authorization", "client credentials",
        "personal access token",
    ],
    "api_reference": [
        "api reference", "rest api", "graphql", "endpoint",
        "openapi", "request", "response", "api documentation",
    ],
    "pricing_docs": [
        "pricing", "plans", "billing", "subscription",
        "per user", "free plan", "free trial", "enterprise plan",
    ],
    "mcp_search": [
        "model context protocol", "mcp server", "mcp client",
        "mcp endpoint", "tools/list", "mcp integration",
    ],
    "webhooks": [
        "webhook", "webhooks", "event subscription",
        "event payload", "webhook endpoint", "event delivery",
    ],
}


def normalize_domain(value):
    if not value:
        return ""

    value = value.strip()

    if "://" not in value:
        value = "https://" + value

    host = urlparse(value).hostname or ""
    host = host.lower()

    return host[4:] if host.startswith("www.") else host


def belongs_to_domain(url, expected_domain, app_name=""):
    host = normalize_domain(url)

    app = app_name.strip().lower()

    if app == "sherlock":
        parsed = urlparse(url)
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

    if app == "slack":
        return (
            host == "slack.com"
            or host.endswith(".slack.com")
            or host == "docs.slack.dev"
        )

    if app == "freshdesk":
        return host in {
            "freshdesk.com",
            "developers.freshdesk.com",
            "support.freshdesk.com",
        }

    if app == "ecwid":
        return host in {
            "api-docs.ecwid.com",
            "docs.ecwid.com",
            "developers.ecwid.com",
        }

    if app == "fanbasis":
        return host in {
            "fanbasis.com",
            "home.fanbasis.com",
            "app.fanbasis.com",
            "dev-docs.fanbasis.com",
            "commas.com",
        }

    return bool(
        host
        and expected_domain
        and (
            host == expected_domain
            or host.endswith("." + expected_domain)
        )
    )


def inspect_url(client, url):
    try:
        response = client.get(url, follow_redirects=True)
        response.raise_for_status()

        content_type = response.headers.get("content-type", "").lower()
        body_start = response.content[:16].lstrip()

        is_pdf = (
            "application/pdf" in content_type
            or body_start.startswith(b"%PDF-")
        )

        if is_pdf:
            return {
                "http_status": response.status_code,
                "final_url": str(response.url),
                "content_type": content_type,
                "page_title": "",
                "page_text": "",
                "page_text_length": 0,
                "fetch_status": "success",
                "fetch_error": "",
            }

        if (
            not content_type.startswith("text/")
            and "html" not in content_type
            and "xml" not in content_type
            and "json" not in content_type
            and content_type
        ):
            return {
                "http_status": response.status_code,
                "final_url": str(response.url),
                "content_type": content_type,
                "page_title": "",
                "page_text": "",
                "page_text_length": 0,
                "fetch_status": "success",
                "fetch_error": "",
            }

        soup = BeautifulSoup(response.text, "html.parser")

        title = soup.title.get_text(" ", strip=True) if soup.title else ""

        for element in soup([
            "script", "style", "noscript", "svg",
            "nav", "footer",
        ]):
            element.decompose()

        text = soup.get_text(" ", strip=True)

        return {
            "http_status": response.status_code,
            "final_url": str(response.url),
            "content_type": content_type,
            "page_title": title,
            "page_text": text[:30000],
            "page_text_length": len(text),
            "fetch_status": "success",
            "fetch_error": "",
        }

    except Exception as error:
        return {
            "http_status": "",
            "final_url": "",
            "content_type": "",
            "page_title": "",
            "page_text": "",
            "page_text_length": 0,
            "fetch_status": "failed",
            "fetch_error": str(error)[:500],
        }


def assess_relevance(document_type, title, url, text, app_name=""):
    import re

    body = (text or "").lower()
    app = (app_name or "").strip().lower()
    matched = []

    if document_type == "auth_docs":
        # Require an authentication instruction, not a passing mention.
        patterns = {
            "authentication instructions": (
                r"authenticate.{0,100}(api|request|application)"
            ),
            "oauth authentication": (
                r"oauth(?: 2\.0)? authentication"
            ),
            "explicit oauth flow": (
                r"(?:supports?|uses?|using|configure(?:d)? with)\\s+"
                r"oauth(?: 2\\.0)?(?:\\s+(?:flow|authentication|authorization))"
                r"|oauth(?: 2\\.0)?\\s+(?:flow|grant)\\s+"
                r"(?:is supported|is used|for authentication)"
                r"|(?:types? of authentication|types? of authorization)"
                r".{0,120}oauth(?: 2\\.0)?"
                r"|oauth(?: 2\\.0)?\\s+(?:flow|grant)"
                r".{0,100}(?:integration|application|authorization)"
            ),
            "oauth credential configuration": (
                r"(?:initialize|initialise|configure|create|instantiate)"
                r".{0,100}(?:oauth credentials|client.?id.{0,50}client.?secret)"
                r"|(?:oauth credentials|client.?id.{0,50}client.?secret)"
                r".{0,100}(?:initialize|initialise|configure|sdk|client)"
            ),
            "oauth access token authorization": (
                r"(?:api|this api|requests?).{0,100}"
                r"(?:uses?|requires?|authorized with|authorised with)"
                r".{0,50}oauth(?: 2\\.0)?"
                r"|oauth access token.{0,100}(?:api|request)"
            ),
            "authorization header": (
                r"authorization header"
            ),
            "api key usage": (
                r"(?:api key|api keys).{0,100}"
                r"(?:generate|create|use|include|send|authenticate)"
            ),
            "access token usage": (
                r"access token.{0,100}"
                r"(?:obtain|generate|include|send|request|exchange)"
            ),
            "client credentials flow": (
                r"client credentials.{0,100}(?:flow|grant|token)"
            ),
            "personal access token instructions": (
                r"personal access token.{0,100}"
                r"(?:create|generate|use|revoke)"
            ),
        }

        # Security warnings about leaked credentials are not auth guidance.
        if re.search(
            r"(leaked|compromised|exposed|stolen).{0,100}"
            r"(access token|api key|client secret)",
            body,
        ):
            return 0, []

        for label, pattern in patterns.items():
            if re.search(pattern, body, re.IGNORECASE):
                matched.append(label)

    elif document_type == "mcp_search":
        # Reject evidence explicitly describing another product's MCP.
        if app == "zoho crm" and re.search(
            r"bigin.{0,120}\bmcp\b|\bmcp\b.{0,120}bigin",
            body,
        ):
            return 0, []

        # Reject a named third-party MCP server as evidence of the
        # researched app's own implementation.
        third_party_servers = re.findall(
            r"(?:connected to|connect to|query|use)\s+"
            r"(?:the\s+)?([a-z0-9.-]+)\s+mcp\s+server",
            text or "",
            re.IGNORECASE,
        )
        app_token = re.sub(r"[^a-z0-9]", "", app)
        if any(
            re.sub(r"[^a-z0-9]", "", owner.lower()) not in app_token
            for owner in third_party_servers
        ):
            return 0, []

        patterns = {
            "MCP implementation documentation": (
                r"mcp\s+(?:getting started|authentication|available tools|"
                r"server|servers|endpoint)"
            ),
            "Model Context Protocol implementation": (
                r"(?:implement|deploy|configure|host|connect to)\s+"
                r"(?:an?\s+)?(?:mcp|model context protocol)"
            ),
            "MCP integration support": (
                r"(?:supports|support for)\s+mcp"
            ),
        }

        for label, pattern in patterns.items():
            if re.search(pattern, body, re.IGNORECASE):
                matched.append(label)

    else:
        # Other document types retain their existing heuristic for now.
        terms = RELEVANCE_TERMS.get(document_type, [])
        combined = f"{title} {url} {text}".lower()
        matched = [term for term in terms if term in combined]

    return len(matched), matched



def verify_sources(limit=None, app_name=None, url=None):
    from collections import Counter

    with INPUT_FILE.open(encoding="utf-8", newline="") as file:
        sources = list(csv.DictReader(file))

    existing = []

    if OUTPUT_FILE.exists():
        with OUTPUT_FILE.open(encoding="utf-8", newline="") as file:
            existing = list(csv.DictReader(file))

    key_fields = ("app_name", "document_type", "url")

    def make_key(row):
        return tuple(
            str(row.get(field, "")).strip().lower()
            for field in key_fields
        )

    existing_keys = {make_key(row) for row in existing}

    pending = [
        row for row in sources
        if make_key(row) not in existing_keys
        and (
            app_name is None
            or row.get("app_name", "").strip().lower()
            == app_name.strip().lower()
        )
        and (
            url is None
            or row.get("url", "").strip().rstrip("/")
            == url.strip().rstrip("/")
        )
    ]

    if limit is not None:
        pending = pending[:limit]

    print("Existing verified records:", len(existing))
    print("New candidate records:", len(pending))

    if not pending:
        print("No new candidate records to verify.")
        return

    output = []

    with httpx.Client(
        timeout=20,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; AppResearchBot/1.0)"
        },
    ) as client:

        for index, source in enumerate(pending, start=1):
            app = source["app_name"]
            url = source["url"]
            doc_type = source.get("document_type", "")

            expected_domain = normalize_domain(
                source.get("expected_domain", "")
            )

            print(
                f"[{index}/{len(pending)}] {app} | "
                f"{doc_type} | {url[:75]}",
                flush=True,
            )

            original_domain_match = belongs_to_domain(
                url, expected_domain, app
            )

            if not original_domain_match:
                page = {
                    "http_status": "",
                    "final_url": url,
                    "content_type": "",
                    "page_title": "",
                    "page_text": "",
                    "page_text_length": 0,
                    "fetch_status": "skipped",
                    "fetch_error": "Rejected by official-domain allowlist; URL not fetched.",
                }
                final_domain_match = False
            else:
                page = inspect_url(client, url)

                final_domain_match = belongs_to_domain(
                    page["final_url"], expected_domain, app
                )

            score, signals = assess_relevance(
                doc_type,
                page["page_title"],
                page["final_url"],
                page["page_text"],
                app_name=app,
            )

            app_name_match = app.lower() in (
                source.get("title", "") + " " +
                page["page_title"] + " " +
                page["page_text"][:5000]
            ).lower()

            if page["fetch_status"] == "skipped":
                review_status = "original_domain_mismatch"
            elif page["fetch_status"] != "success":
                review_status = "fetch_failed"
            elif not expected_domain:
                review_status = "missing_expected_domain"
            elif not original_domain_match:
                review_status = "original_domain_mismatch"
            elif not final_domain_match:
                review_status = "redirected_outside_official_domain"
            elif (
                "application/pdf" in page.get("content_type", "").lower()
                or not page["page_text"]
                and page.get("content_type", "").lower()
                and not (
                    page["content_type"].lower().startswith("text/")
                    or "html" in page["content_type"].lower()
                    or "xml" in page["content_type"].lower()
                    or "json" in page["content_type"].lower()
                )
            ):
                review_status = "non_text_content"
            elif page["page_text_length"] < 250:
                review_status = "insufficient_page_content"
            elif score == 0:
                review_status = "official_low_relevance"
            else:
                review_status = "official_relevance_candidate"

            output.append({
                **source,
                **page,
                "original_domain_match": original_domain_match,
                "domain_allowlisted": final_domain_match,
                "app_name_match": app_name_match,
                "relevance_score": score,
                "relevance_signals": "; ".join(signals),
                "review_status": review_status,
                "human_verified": False,
            })

            time.sleep(0.3)

    # Preserve every existing record and append only unseen keys.
    merged = list(existing)
    merged_keys = {make_key(row) for row in merged}

    for row in output:
        key = make_key(row)
        if key not in merged_keys:
            merged.append(row)
            merged_keys.add(key)

    # Keep a stable union of columns in case the schema evolves.
    fields = list(dict.fromkeys(
        field
        for row in merged
        for field in row.keys()
    ))

    with OUTPUT_FILE.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=fields,
            extrasaction="ignore",
            quoting=csv.QUOTE_ALL,
            doublequote=True,
        )
        writer.writeheader()
        writer.writerows(merged)

    print("\nINCREMENTAL SOURCE VERIFICATION SUMMARY")
    print("New URLs inspected:", len(output))
    print("Previously verified records preserved:", len(existing))
    print("Total verified records:", len(merged))
    print("Output:", OUTPUT_FILE)

    print("\nNEW RECORD REVIEW STATUS")
    for status, count in Counter(
        row["review_status"] for row in output
    ).most_common():
        print(f"{status}: {count}")

    print("\nNEW RECORD DOCUMENT TYPE COVERAGE")
    counts = Counter(
        (row["document_type"], row["review_status"])
        for row in output
    )

    for (doc_type, status), count in sorted(counts.items()):
        print(f"{doc_type} | {status}: {count}")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--app", type=str, default=None)
    parser.add_argument("--url", type=str, default=None)
    args = parser.parse_args()

    verify_sources(
        limit=args.limit,
        app_name=args.app,
        url=args.url,
    )
