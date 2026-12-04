import argparse
import json
import re
from pathlib import Path
from urllib.parse import urlparse

import pandas as pd
from agent.schema import AppResearch, Evidence, ResearchBatch

ROOT = Path(__file__).resolve().parents[1]
INPUT = ROOT / "data/verified_sources.csv"
APPS = ROOT / "data/apps.csv"
OUT = ROOT / "data/first_pass_research_v2.jsonl"
CSV = ROOT / "data/first_pass_research_v2.csv"


def clean(value):
    if value is None or pd.isna(value):
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def source_url(row):
    return clean(row.get("final_url")) or clean(row.get("url"))


def official(url, expected_domain, app_name=""):
    host = (urlparse(str(url)).hostname or "").lower()
    domain_value = clean(expected_domain).lower()

    app = app_name.strip().lower()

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

    if not host or not domain_value:
        return False

    if "://" in domain_value:
        domain = (urlparse(domain_value).hostname or "").lower()
    else:
        domain = (urlparse("//" + domain_value).hostname or "").lower()

    return bool(domain) and (host == domain or host.endswith("." + domain))


def zoho_crm_relevant(row):
    url = source_url(row)
    path = (urlparse(url).path or "").lower()
    title = " ".join([
        clean(row.get("title")),
        clean(row.get("page_title")),
    ]).lower()

    crm_path = bool(re.search(
        r"(?:^|[/_-])crm(?:[/_.?-]|$)",
        path,
    ))

    crm_title = bool(re.search(r"\bzoho\s+crm\b", title))

    return crm_path or crm_title


def path_of(url):
    return (urlparse(str(url)).path or "").lower()



def classify_mcp_source(row, text, app_name=""):
    url = source_url(row)
    dedicated = bool(re.search(
        r"/mcp(?:[-/]|$)|mcp-server",
        path_of(url),
        re.I,
    ))

    if clean(row.get("document_type")) != "mcp_search" and not dedicated:
        return None

    if app_name == "Zoho CRM" and re.search(r"/community/|community\.", url, re.I):
        return None

    if app_name == "DealCloud" and not dedicated:
        return None

    if app_name == "Front" and "developer-discussion-39" in url:
        return None

    if re.search(r"\bklavis\b|strata mcp server", text, re.I):
        return None

    if re.search(
        r"MCP servers? (?:are )?in beta.{0,160}(?:not live|not yet)|"
        r"not live yet.{0,160}MCP",
        text,
        re.I | re.S,
    ):
        return "unavailable"

    explicit = re.search(
        r"(?:official.{0,80})?MCP server|"
        r"MCP connector|"
        r"Model Context Protocol.{0,160}(?:server|connector)",
        text,
        re.I | re.S,
    )

    instructions = re.search(
        r"(?:configure|install|connect|enable|run|set up).{0,180}"
        r"(?:MCP server|Model Context Protocol)|"
        r"(?:MCP server|Model Context Protocol).{0,220}"
        r"(?:endpoint|configure|connect|install|set up|Settings.{0,60}MCP)",
        text,
        re.I | re.S,
    )

    return "official" if explicit and instructions else None


def mcp_source_score(row, text, app_name=""):
    url = source_url(row)
    path = path_of(url)
    title = " ".join([
        clean(row.get("title")),
        clean(row.get("page_title")),
    ]).lower()

    # Known false positives: these pages discuss MCP but do not
    # document the vendor's own MCP server.
    if app_name == "Discord" and "/servers/" in path:
        return -1
    if app_name == "Jira" and "rovo-a2a" in path:
        return -1
    if app_name == "Zendesk" and "academy.zendesk.com" in url:
        return -1
    if app_name == "Stripe" and "/customers/" in path:
        return -1

    dedicated_url = bool(re.search(
        r"/(?:mcp|mcp-server|model-context-protocol)(?:[-/]|$)",
        path,
        re.I,
    ))
    title_mentions_mcp = bool(re.search(
        r"\bmcp\b|model context protocol",
        title,
        re.I,
    ))
    setup_language = bool(re.search(
        r"\b(?:install|configure|connect|enable|add|set up)\b"
        r".{0,180}\b(?:mcp server|mcp endpoint|model context protocol)\b|"
        r"\b(?:mcp server|mcp endpoint|model context protocol)\b"
        r".{0,220}\b(?:install|configure|connect|endpoint|settings)\b",
        text,
        re.I | re.S,
    ))

    score = 0
    score += 5 if dedicated_url else 0
    score += 4 if title_mentions_mcp else 0
    score += 2 if setup_language else 0
    score += 1 if clean(row.get("document_type")) == "mcp_search" else 0

    if re.search(r"/(?:blog|newsroom|customers?)/", path, re.I):
        score -= 2

    # Generic landing pages should not outrank specific MCP documentation.
    if path.strip("/") in {"", "docs", "developers", "resources", "integrations"}:
        score -= 3

    return score

def source_type(row):
    kind = clean(row.get("document_type"))
    url = source_url(row).lower()

    if "pricing" in url or kind == "pricing_docs":
        return "official_pricing"
    if "api" in url or kind == "api_reference":
        return "official_api_reference"
    if "newsroom" in url or "blog" in url:
        return "official_blog"
    return "official_docs"


def context(text, pattern, before=220, after=400):
    match = re.search(pattern, text, re.I | re.S)
    if not match:
        return None

    start = max(0, match.start() - before)
    end = min(len(text), match.end() + after)
    return text[start:end].strip()[:650]


def is_navigation(text):
    words = re.findall(r"[a-zA-Z]+", text.lower())

    if len(words) < 8:
        return False

    nav = {
        "navigation", "overview", "guides", "tutorial",
        "getting", "started", "developers", "introduction",
        "components", "primitives", "changelog", "support",
        "documentation", "home", "settings", "resources",
    }

    return sum(word in nav for word in words) >= 5



def is_auth_evidence_source(row):
    """Limit authentication claims to relevant official auth/API docs."""
    kind = clean(row.get("document_type")).lower()
    path = path_of(source_url(row)).lower()

    if kind not in {"auth_docs", "api_reference"}:
        return False

    return not any(
        part in path
        for part in ("/blog/", "/community/", "/tutorial/", "/webhook", "/webhooks")
    )


def is_api_reference_source(row):
    """Exclude blogs, tutorials, legal pages, and generic docs landing pages."""
    if clean(row.get("document_type")).lower() != "api_reference":
        return False

    path = path_of(source_url(row)).lower()
    if any(
        part in path
        for part in (
            "/blog/", "/community/", "/tutorial/",
            "/privacy-policy", "/terms-of-service",
            "/data-processing-agreement",
        )
    ):
        return False

    return path.rstrip("/") not in {"/docs", "/documentation", "/developers"}


def pricing_source_matches_app(app_name, row, text):
    """Do not apply SendGrid Email API pricing to Twilio as a whole."""
    if app_name.strip().lower() != "twilio":
        return True

    url = source_url(row).lower()
    title = clean(row.get("page_title") or row.get("title")).lower()
    body = (text or "")[:2500].lower()

    return not (
        "/products/email-api/" in url
        or "sendgrid" in title
        or "sendgrid" in body
    )


def find_claim(docs, pattern, predicate=None, preferred=None):
    ordered = docs

    if preferred:
        ordered = sorted(
            docs,
            key=lambda item: 0 if preferred(item[0], item[1]) else 1,
        )

    for row, text in ordered:
        snippet = context(text, pattern)

        if not snippet or is_navigation(snippet):
            continue

        if predicate and not predicate(snippet):
            continue

        return row, snippet

    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--apps",
        help="Comma-separated app names to process."
    )
    parser.add_argument(
        "--batch-name",
        help="Write batch-specific outputs without overwriting baseline files."
    )
    args = parser.parse_args()

    pages = pd.read_csv(INPUT).fillna("")
    apps = pd.read_csv(APPS).fillna("")

    output_jsonl = OUT
    output_csv = CSV

    if args.apps:
        requested = [
            name.strip()
            for name in args.apps.split(",")
            if name.strip()
        ]
        available = set(apps["app_name"].astype(str))
        unknown = sorted(set(requested) - available)

        if unknown:
            raise ValueError(f"Unknown app names: {unknown}")

        apps = apps[apps["app_name"].isin(requested)].copy()
        apps = apps.set_index("app_name").loc[requested].reset_index()

        if not args.batch_name:
            raise ValueError("--batch-name is required with --apps.")

        safe_name = re.sub(r"[^A-Za-z0-9_-]+", "_", args.batch_name)
        output_jsonl = ROOT / "data" / f"first_pass_research_v2_{safe_name}.jsonl"
        output_csv = ROOT / "data" / f"first_pass_research_v2_{safe_name}.csv"

    required = {
        "app_name", "category", "page_text", "url",
        "final_url", "expected_domain",
        "fetch_status", "domain_allowlisted",
        "review_status", "app_name_match",
    }

    missing = required - set(pages.columns)
    if missing:
        raise ValueError(f"Missing columns: {sorted(missing)}")

    results = []

    for _, app in apps.iterrows():
        name = clean(app["app_name"])
        category = clean(app["category"])

        group = pages[
            (pages.app_name == name)
            & (pages.fetch_status == "success")
        ]

        group = group[
            (group["review_status"] == "official_relevance_candidate")
            & (group["domain_allowlisted"].astype(str).str.lower().isin(["true", "1"]))
            & (group["app_name_match"].astype(str).str.lower().isin(["true", "1"]))
        ]
        group = group[
            group.apply(
                lambda row: official(
                    source_url(row),
                    row.get("expected_domain"),
                    name,
                ),
                axis=1,
            )
        ]

        # Scoped exception: Podio's official API-key page is classified
        # low-relevance by generic scoring, but directly documents the
        # account sign-in/sign-up requirement for key generation.
        if name == "Podio":
            podio_key = pages[
                (pages.app_name == name)
                & (pages.fetch_status == "success")
                & (pages.review_status == "official_low_relevance")
                & (pages["domain_allowlisted"].astype(str).str.lower().isin(["true", "1"]))
                & (pages["app_name_match"].astype(str).str.lower().isin(["true", "1"]))
            ]

            podio_key = podio_key[
                podio_key.apply(
                    lambda row: (
                        path_of(source_url(row)) == "/api-key"
                        and official(
                            source_url(row),
                            row.get("expected_domain"),
                            name,
                        )
                    ),
                    axis=1,
                )
            ]

            group = pd.concat(
                [group, podio_key],
                ignore_index=True,
            ).drop_duplicates(
                subset=["app_name", "document_type", "url", "final_url"]
            )

        # HighLevel-specific official documentation exception.
        # These exact pages are relevant, but generic app-name matching
        # misses the Authorization and API Introduction pages.
        if name == "GoHighLevel":
            highlevel_paths = {
                "/docs/authorization/authorization_doc": "auth_docs",
                "/docs/authorization/privateintegrationstoken": "auth_docs",
                "/docs/intro/index.html": "api_reference",
            }

            extra = pages[
                (pages.app_name == name)
                & (pages.fetch_status == "success")
                & (
                    pages["domain_allowlisted"]
                    .astype(str).str.lower().isin(["true", "1"])
                )
            ]

            extra = extra[
                extra.apply(
                    lambda row: (
                        path_of(source_url(row)).rstrip("/")
                        in highlevel_paths
                        and clean(row.get("document_type"))
                        == highlevel_paths[
                            path_of(source_url(row)).rstrip("/")
                        ]
                        and official(
                            source_url(row),
                            row.get("expected_domain"),
                            name,
                        )
                    ),
                    axis=1,
                )
            ]

            group = pd.concat(
                [group, extra],
                ignore_index=True,
            ).drop_duplicates(
                subset=["app_name", "document_type", "url", "final_url"]
            )

        # Zoho's corporate domain hosts multiple products.
        # Require CRM-specific URL paths or page titles.
        if name == "Zoho CRM":
            group = group[
                group.apply(zoho_crm_relevant, axis=1)
            ]

        docs = [
            (row, clean(row.page_text))
            for _, row in group.iterrows()
            if clean(row.page_text)
        ]

        evidence = []
        seen = set()

        def add_evidence(field, row, snippet):
            evidence_url = source_url(row)
            key = (field, evidence_url, snippet)

            if key in seen:
                return

            seen.add(key)

            evidence.append(Evidence(
                field_name=field,
                url=evidence_url,
                snippet=snippet,
                source_type=source_type(row),
                verified=False,
            ))

        def claim(field, pattern, predicate=None, preferred=None):
            claim_docs = docs
            if field == "auth_methods":
                claim_docs = [
                    (row, text) for row, text in docs
                    if is_auth_evidence_source(row)
                ]
            elif field == "api_types":
                claim_docs = [
                    (row, text) for row, text in docs
                    if is_api_reference_source(row)
                ]

            found = find_claim(
                claim_docs,
                pattern,
                predicate=predicate,
                preferred=preferred,
            )

            if found:
                row, snippet = found
                add_evidence(field, row, snippet)
                return snippet

            return None

        # --------------------------------------------------
        # AUTHENTICATION
        # --------------------------------------------------

        auth = []

        oauth_pattern = (
            r"implements OAuth\s*2(?:\.0)?|"
            r"OAuth\s*2(?:\.0)?\s+(?:authorization code|tokens|flow)|"
            r"authorization code\s*\+\s*PKCE|"
            r"client credentials.{0,100}OAuth|"
            r"configure your app to use OAuth|"
            r"OAuth access token|"
            r"uses OAuth\s*2(?:\.0)? to provide secure access|"
            r"automatic OAuth(?:\s*2(?:\.0)?)?\s+flows?"
        )

        oauth_claim = claim("auth_methods", oauth_pattern)

        # Source-specific OAuth wording missed by the generic matcher.
        # Keep these fallbacks tied to known official documentation.
        if not oauth_claim and name == "Salesforce":
            oauth_claim = claim(
                "auth_methods",
                r"supported OAuth flows|OAuth flows",
                predicate=lambda snippet: (
                    re.search(
                        r"API calls.{0,180}OAuth flows|"
                        r"OAuth flows.{0,180}API calls",
                        snippet,
                        re.I | re.S,
                    ) is not None
                ),
                preferred=lambda row, text: (
                    "trailhead.salesforce.com" in source_url(row).lower()
                    and "api_basics_overview" in source_url(row).lower()
                ),
            )

        if not oauth_claim and name == "Zoho CRM":
            oauth_claim = claim(
                "auth_methods",
                r"OAuth\s*2\.0.{0,180}(?:utilized by Zoho CRM APIs|"
                r"for authorization)|"
                r"Zoho CRM APIs.{0,180}OAuth\s*2\.0",
                predicate=lambda snippet: (
                    "oauth" in snippet.lower()
                    and (
                        "zoho crm" in snippet.lower()
                        or "graphql" in snippet.lower()
                    )
                ),
                preferred=lambda row, text: (
                    "community.zoho.com/developer/crm/apis"
                    in source_url(row).lower()
                    or "kaizen-197" in source_url(row).lower()
                ),
            )

        if oauth_claim:
            auth.append("oauth2")

        # API key must be used for API authentication, not merely
        # mentioned as a developer-account feature.
        api_key_pattern = (
            r"Authorization.{0,100}YOUR_API_KEY|"
            r"Authorization.{0,100}API_KEY|"
            r"API key.{0,160}(?:Authorization header|"
            r"request header|authentication header|"
            r"make requests|authenticate|API requests)|"
            r"(?:send|provide|include|pass|generate|create).{0,100}"
            r"API key.{0,120}(?:request|header|endpoint|"
            r"API|workspace)"
        )

        if claim(
            "auth_methods",
            api_key_pattern,
            preferred=lambda row, text:
                clean(row.get("document_type")) == "api_reference",
        ):
            auth.append("api_key")

        # Bearer describes how an access token is transmitted.
        # It is not counted as a separate credential type.

        if claim(
            "auth_methods",
            r"personal access token.{0,120}"
            r"(?:API|request|header|authentication)",
        ):
            auth.append("personal_access_token")

        if claim(
            "auth_methods",
            r"HTTP Basic authentication|"
            r"Basic authentication.{0,100}(?:API|request|header)",
            predicate=lambda snippet: not re.search(
                r"(?:API keys?.{0,180}Basic|Basic.{0,180}API keys?|"
                r"webhook destination|webhook URL|"
                r"client[_ ]?id.{0,180}client[_ ]?secret|"
                r"client[_ ]?secret.{0,180}client[_ ]?id)",
                snippet,
                re.I | re.S,
            ),
        ):
            auth.append("basic")

        auth = list(dict.fromkeys(auth))

        # --------------------------------------------------
        # API TYPES
        # --------------------------------------------------

        api_types = []

        api_patterns = {
            "REST": (
                r"\bRESTful\b|RESTful API|RESTful interface|REST API|REST and GraphQL|"
                r"REST API integration|/rest/core/|"
                r"/rest-api/endpoint-reference/"
            ),
            "GraphQL": (
                r"GraphQL API|GraphQL APIs|"
                r"REST and GraphQL|"
                r"GraphQL.{0,80}API|API.{0,80}GraphQL|"
                r"/graphql/"
            ),
            "Other": r"SOAP API|gRPC API",
        }

        for api, pattern in api_patterns.items():
            if claim(
                "api_types",
                pattern,
                preferred=lambda row, text:
                    clean(row.get("document_type")) == "api_reference",
            ):
                api_types.append(api)

        # --------------------------------------------------
        # MCP
        # --------------------------------------------------

        mcp_status = "unclear"
        mcp_url = None
        mcp_candidates = []

        for row, text in docs:
            result = classify_mcp_source(row, text, name)
            if result is None:
                continue

            score = mcp_source_score(row, text, name)
            if score >= 3:
                mcp_candidates.append((score, result, row, text))

        if mcp_candidates:
            score, result, row, text = max(
                mcp_candidates,
                key=lambda item: item[0],
            )
            mcp_url = source_url(row)

            if result == "official":
                mcp_status = "official"
                pattern = (
                    r"(?:official.{0,80})?MCP server|"
                    r"MCP connector|Model Context Protocol"
                )
            else:
                pattern = r"MCP servers? (?:are )?in beta|not live yet"

            snippet = context(text, pattern)
            if snippet:
                add_evidence("mcp_status", row, snippet)

        # --------------------------------------------------
        # RATE LIMITS
        # --------------------------------------------------

        rate_pattern = (
            r"(?:rate limits?|rate limiting|request quota)"
            r".{0,300}?"
            r"(?:requests?|reqs?)\s*[:|]?\s*"
            r"\d[\d,]*\s*(?:per|/)\s*"
            r"(?:second|minute|hour|day|sec|min|hr)\b|"
            r"(?:rate limits?|rate limiting|request quota)"
            r".{0,300}?"
            r"\d[\d,]*\s*(?:requests?|reqs?)\s*"
            r"(?:per|/)\s*"
            r"(?:second|minute|hour|day|sec|min|hr)\b"
        )

        rate_found = find_claim(
            docs,
            rate_pattern,
            preferred=lambda row, text:
                clean(row.get("document_type")) == "api_reference",
        )

        rate_limits = None

        if rate_found:
            row, snippet = rate_found
            rate_match = re.search(
                r"(?:requests?|reqs?)\s*[:|]?\s*(\d[\d,]*)\s*(?:per|/)\s*"
                r"(second|minute|hour|day|sec|min|hr)\b|"
                r"(\d[\d,]*)\s*(?:requests?|reqs?)\s*(?:per|/)\s*"
                r"(second|minute|hour|day|sec|min|hr)\b|"
                r"(?:requests?|reqs?)\s*(?:per|/)\s*"
                r"(second|minute|hour|day|sec|min|hr)\s*[:|]?\s*(\d[\d,]*)\b",
                snippet,
                re.I,
            )

            if rate_match:
                if rate_match.group(1):
                    amount = int(rate_match.group(1).replace(",", ""))
                    unit = rate_match.group(2).lower()
                elif rate_match.group(3):
                    amount = int(rate_match.group(3).replace(",", ""))
                    unit = rate_match.group(4).lower()
                else:
                    unit = rate_match.group(5).lower()
                    amount = int(rate_match.group(6).replace(",", ""))
                unit = {
                    "sec": "second",
                    "min": "minute",
                    "hr": "hour",
                }.get(unit, unit)

                rate_limits = f"{amount} requests per {unit}"
                add_evidence(
                    "rate_limits",
                    row,
                    f"Rate limits: {rate_limits}.",
                )

        # --------------------------------------------------
        # WEBHOOKS
        # --------------------------------------------------

        webhook_pattern = (
            r"(?:subscribe|register|configure|create).{0,140}"
            r"(?:webhook|event subscription)|"
            r"(?:webhook|event subscription).{0,140}"
            r"(?:delivery endpoint|callback URL|"
            r"event types|subscription endpoint)|"
            r"webhook events are sent to|"
            r"webhook payload.{0,120}(?:POST|endpoint)|"
            r"register a webhook endpoint"
        )

        webhook = None
        webhook_found = None

        for row, text in sorted(
            docs,
            key=lambda item: 0 if path_of(source_url(item[0])).rstrip("/").endswith(
                "/developers/extend/webhooks"
            ) else 1,
        ):
            if not path_of(source_url(row)).rstrip("/").endswith(
                "/developers/extend/webhooks"
            ):
                continue

            snippet = context(
                text,
                r"Twenty sends an HTTP POST to your URL",
                before=0,
                after=500,
            )
            if snippet:
                webhook_found = (row, snippet)
                break

        if webhook_found:
            row, snippet = webhook_found
            add_evidence("webhooks", row, snippet)
            webhook = snippet
        else:
            webhook = claim(
                "webhooks",
                webhook_pattern,
                predicate=lambda snippet: bool(re.search(
                    r"webhook.{0,160}(?:GET|POST|PUT|DELETE|endpoint|"
                    r"event|subscription|payload)|"
                    r"(?:GET|POST|PUT|DELETE).{0,100}webhook|"
                    r"webhook events are sent to|"
                    r"create a new webhook|list webhooks",
                    snippet,
                    re.I,
                )),
                preferred=lambda row, text: (
                    path_of(source_url(row)).rstrip("/").endswith("/webhooks")
                    or (
                        "webhook" in path_of(source_url(row))
                        and clean(row.get("document_type")) == "api_reference"
                    )
                ),
            )

        webhooks = True if webhook else None

        # --------------------------------------------------
        # --------------------------------------------------
        # --------------------------------------------------
        # PRICING AND SELF-SERVE ACCESS
        # --------------------------------------------------

        pricing_floor = None
        self_serve_status = "unclear"
        access_requirements = None

        pricing_docs = [
            (row, text)
            for row, text in docs
            if (
                (
                    clean(row.get("document_type")) == "pricing_docs"
                    or re.search(
                        r"/pricing|/billing|/plans?|/faq",
                        path_of(source_url(row)),
                        re.I,
                    )
                )
                and re.search(
                    r"/(?:pricing|billing|plans?|[^/]*faq)(?:/|$)",
                    path_of(source_url(row)),
                    re.I,
                )
            )
        ]

        free_plan_pattern = (
            r"(?:free plan.{0,120}(?:costs nothing|"
            r"\$\s*0|up to \d+ users)|"
            r"does .{0,80}have a free plan.{0,100}"
            r"(?:yes|the free plan)|"
            r"free\s*\(\s*self.hosted\s*\)|"
            r"can i use .{0,60} for free.{0,120}"
            r"self-host.{0,100}at no cost)"
        )

        free_trial_pattern = (
            r"\bfree trial\b|"
            r"(?:sign up for|start|starts with|offers?)\s+"
            r"(?:a\s+)?\d{1,2}[- ]day trial"
        )

        commercial_found = None
        commercial_type = None

        # A permanent free plan takes precedence over a temporary trial.
        for label, pattern in [
            ("free_plan", free_plan_pattern),
            ("free_trial", free_trial_pattern),
        ]:
            for row, text in pricing_docs:
                snippet = context(
                    text,
                    pattern,
                    before=180,
                    after=350,
                )
                if snippet and pricing_source_matches_app(name, row, text):
                    commercial_found = (row, text, snippet)
                    commercial_type = label
                    break

            if commercial_found:
                break

        if commercial_found:
            row, full_text, snippet = commercial_found

            if commercial_type == "free_plan":
                self_serve_status = "free"
                self_hosted_free = bool(
                    re.search(
                        r"(?:self.host.{0,250}at no cost|"
                        r"at no cost.{0,250}self.host|"
                        r"free\s*\(\s*self.hosted\s*\))",
                        full_text,
                        re.I | re.S,
                    )
                )

                if self_hosted_free:
                    access_requirements = (
                        "Free self-hosted plan; cloud pricing and "
                        "API-specific plan entitlement require separate "
                        "verification."
                    )
                    pricing_floor = "$0 (self-hosted)"
                else:
                    access_requirements = (
                        "A permanent free product plan is documented; "
                        "API-specific availability and feature entitlements "
                        "are not established by this pricing evidence."
                    )

                    if re.search(
                        r"(?:free plan.{0,180}(?:costs nothing|"
                        r"\$\s*0)|"
                        r"free.{0,100}\$\s*0|"
                        r"\$\s*0.{0,100}free)",
                        full_text,
                        re.I | re.S,
                    ):
                        pricing_floor = "$0"

                add_evidence("self_serve_status", row, snippet)
                add_evidence("access_requirements", row, snippet)

                if pricing_floor:
                    add_evidence("pricing_floor", row, snippet)

            else:
                self_serve_status = "free_trial"

                duration = re.search(
                    r"\b(\d{1,2})[- ]day free trial\b",
                    full_text,
                    re.I,
                )
                no_card = re.search(
                    r"no credit card required|without (?:a )?credit card",
                    full_text,
                    re.I,
                )

                if duration:
                    trial_description = (
                        f"A {duration.group(1)}-day product trial is available"
                    )
                else:
                    trial_description = (
                        "A time-limited product trial is documented"
                    )

                if no_card:
                    trial_description += " without a credit card"

                access_requirements = (
                    trial_description
                    + "; API-specific availability and post-trial "
                    "requirements remain unconfirmed."
                )

                add_evidence("self_serve_status", row, snippet)
                add_evidence("access_requirements", row, snippet)

        # Podio's official API-key page explicitly requires account
        # registration or sign-in before generating a key.
        if name == "Podio":
            account_claim = claim(
                "access_requirements",
                r"sign in or sign up.{0,180}API key|"
                r"API key.{0,180}sign in or sign up",
                preferred=lambda row, text: (
                    "api-key" in source_url(row).lower()
                ),
            )
            if account_claim:
                access_requirements = (
                    "A Podio account is required to generate an API key "
                    "through account settings; OAuth2 is also documented."
                )

        # API BREADTH
        # --------------------------------------------------

        api_doc_rows = [
            (row, text)
            for row, text in docs
            if (
                (
                    is_api_reference_source(row)
                )
                and (
                    name != "Ecwid"
                    or path_of(source_url(row)).rstrip("/") == "/api-reference"
                )
            )
        ]

        terms = [
            "contacts", "companies", "deals", "records", "objects",
            "activities", "users", "messages", "tickets", "orders",
            "products", "invoices", "search", "files", "workflows",
            "events", "campaigns",
        ]

        # Only emit capabilities found in eligible API documentation.
        # Every emitted capability receives its own supporting evidence.
        capabilities = set()

        for term in terms:
            if name == "Ecwid":
                break

            for row, text in api_doc_rows:
                snippet = context(text, rf"\b{re.escape(term)}\b")
                if snippet:
                    capabilities.add(term)
                    add_evidence("api_capabilities", row, snippet)
                    break

        # Slack's official API overview documents named API surfaces.
        # These are API surfaces, not inferred protocol types.
        if name == "Slack":
            slack_surfaces = [
                ("Web API", r"\bWeb API\b"),
                ("Events API", r"\bEvents API\b"),
                ("Slack Status API", r"\bSlack Status API\b"),
                ("Admin API", r"\bAdmin API\b"),
                ("SCIM API", r"\bSCIM API\b"),
                ("Audit Logs API", r"\bAudit Logs API\b"),
                (
                    "Legacy RTM API (deprecated)",
                    r"\bLegacy RTM API\b",
                ),
            ]

            for label, pattern in slack_surfaces:
                for row, text in api_doc_rows:
                    snippet = context(text, pattern)
                    if snippet:
                        capabilities.add(label)
                        add_evidence("api_capabilities", row, snippet)
                        break

        capabilities = sorted(capabilities)

        # Score breadth using functional capabilities, not the number of
        # named API surfaces. Deprecated APIs do not contribute.
        functional_capabilities = [
            item for item in capabilities
            if item in terms
        ]

        breadth = (
            "broad" if len(functional_capabilities) >= 8 else
            "moderate" if len(functional_capabilities) >= 3 else
            "narrow" if functional_capabilities else
            "unclear"
        )

        # Slack explicitly documents 100+ Web API methods. This is
        # direct evidence of broad API coverage, independent of labels.
        if name == "Slack":
            for row, text in api_doc_rows:
                snippet = context(
                    text,
                    r"(?:over|more than)\s+100\s+methods",
                )
                if snippet:
                    breadth = "broad"
                    add_evidence("api_breadth", row, snippet)
                    break

        # Ecwid's REST API overview explicitly documents these
        # resource groups. Restrict this extraction to its actual
        # REST API reference, not the documentation homepage.
        if name == "Ecwid":
            ecwid_resources = [
                ("Store profile", r"Get store profile|Update store profile"),
                ("Orders", r"Orders:\s*Search orders"),
                ("Products", r"Products:\s*Search products"),
                ("Customers", r"Customers:\s*Search customers"),
                ("Categories", r"Categories:\s*Search categories"),
                ("Discounts", r"Discounts:\s*Search promotions"),
                ("Shipping options", r"Shipping options"),
                ("Payment options", r"Payment options"),
                ("Checkout extra fields", r"Checkout extra fields"),
                ("Storefront widget details", r"Storefront widget details"),
            ]

            ecwid_count = 0

            for label, pattern in ecwid_resources:
                for row, text in api_doc_rows:
                    snippet = context(text, pattern)
                    if snippet:
                        if label not in capabilities:
                            capabilities.append(label)
                        add_evidence("api_capabilities", row, snippet)
                        ecwid_count += 1
                        break

            if ecwid_count >= 8:
                breadth = "broad"
                for row, text in api_doc_rows:
                    snippet = context(
                        text,
                        r"REST API allows you to access and manage any store data",
                    )
                    if snippet:
                        add_evidence("api_breadth", row, snippet)
                        break

        # --------------------------------------------------
        # BLOCKERS AND RESULT
        # --------------------------------------------------

        blockers = []

        if not docs:
            blockers.append("No fetched official documentation.")

        auth_notes = (
            "First-pass extraction; manual claim verification required."
        )

        if name == "Ecwid":
            custom_store_claim = claim(
                "auth_notes",
                r"If you customize your own store.{0,180}"
                r"skip OAuth.{0,100}access token",
            )

            if custom_store_claim:
                auth_notes = (
                    "Public apps use OAuth 2.0. Custom-store owners can "
                    "skip OAuth and obtain a store access token directly. "
                    "The documented public and secret token permissions "
                    "should be reviewed separately."
                )

        if not auth:
            blockers.append("Authentication method needs review.")

        if not api_types:
            blockers.append("API type needs review.")

        blockers.append(
            "API credential access and pricing need direct verification."
        )

        if mcp_status == "unclear":
            blockers.append("Official MCP implementation not established.")

        if webhooks is None:
            blockers.append("Webhook support not established.")

        results.append(AppResearch(
            app_name=name,
            category=category,
            description=(
                "Product description requires dedicated official-source review."
            ),
            auth_methods=auth or ["unclear"],
            auth_notes=auth_notes,
            self_serve_status=self_serve_status,
            access_requirements=access_requirements,
            pricing_floor=pricing_floor,
            api_types=api_types,
            api_breadth=breadth,
            api_capabilities=capabilities,
            mcp_status=mcp_status,
            mcp_url=mcp_url,
            rate_limits=rate_limits,
            webhooks=webhooks,
            docs_quality=(
                "good" if len(docs) >= 2 and api_types else
                "limited" if docs else
                "unclear"
            ),
            verdict="unclear",
            blockers=blockers,
            evidence=evidence,
            confidence=0.0,
            needs_human=True,
            verification_status="needs_human",
            verification_notes=[
                "Deterministic first-pass extraction from relevance-screened official-domain pages.",
                "Confidence is uncalibrated and set to zero pending independent verification.",
                "Evidence is not independently verified.",
                "Bearer is treated as token transport, not a separate credential type.",
                "Authentication requires API-specific usage evidence.",
                "Webhook claims require an API endpoint or event-subscription reference.",
                "Third-party MCP integrations are not classified as native MCP.",
                "MCP beta features marked not live remain unclear for buildability.",
                "MCP availability restrictions must be retained during human review.",
                "Rate limits require a numeric value in a rate-limit-specific context.",
                "A free product plan does not establish free API credentials.",
                "All extracted claims require human verification.",
            ],
        ))

    batch = ResearchBatch(results=results)

    with output_jsonl.open("w", encoding="utf-8") as f:
        for result in batch.results:
            f.write(json.dumps(
                result.model_dump(),
                ensure_ascii=False,
            ) + "\n")

    rows = []

    for result in batch.results:
        row = result.model_dump(exclude={"evidence"})

        for field in (
            "auth_methods",
            "api_types",
            "api_capabilities",
            "blockers",
        ):
            row[field] = "; ".join(map(str, row[field]))

        row["evidence_count"] = len(result.evidence)
        row["evidence_urls"] = "; ".join(
            sorted({e.url for e in result.evidence})
        )

        rows.append(row)

    pd.DataFrame(rows).to_csv(output_csv, index=False)

    print("FIRST-PASS EXTRACTION COMPLETE")
    print("Apps processed:", len(batch.results))
    print("Evidence records:", sum(len(r.evidence) for r in batch.results))
    print("JSONL:", output_jsonl)
    print("CSV:", output_csv)

    for r in batch.results:
        print(
            f"{r.app_name:12} "
            f"auth={','.join(r.auth_methods):32} "
            f"api={','.join(r.api_types) or 'unclear':12} "
            f"mcp={r.mcp_status:8} "
            f"rate={r.rate_limits or 'unclear':40} "
            f"webhooks={str(r.webhooks):5} "
            f"evidence={len(r.evidence)}"
        )


if __name__ == "__main__":
    main()
