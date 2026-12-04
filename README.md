# Composio App Research Pipeline

An evidence-led research pipeline evaluating API and agent-integration readiness across 100 SaaS applications in 10 categories.

## Overview

The pipeline combines automated source discovery, source screening, structured extraction, and human review. It keeps unknown values explicit and distinguishes discovered sources from verified claims.

## Current results

| Measure | Result |
|---|---:|
| Applications | 100 |
| Categories | 10 |
| Source candidates discovered | 2,424 |
| Applications with extraction output | 88 |
| Applications with no eligible sources | 12 |
| Evidence entries after reconciliation | 824 |
| Applications with evidence | 87 |
| Human-reviewed field decisions | 47 |
| Agreement on reviewed fields | 39/47 (83.0%) |
| Buildability verdicts still unclear | 100 |

The 83% figure is agreement on a small, CRM-heavy field-review sample—not accuracy across all applications.

## Pipeline

1. **Discover:** find candidate API, authentication, pricing, webhook, and MCP documentation.
2. **Screen:** fetch sources and assess domain and relevance signals.
3. **Extract:** produce structured application profiles and evidence records.
4. **Review:** confirm, qualify, or correct selected fields using human evidence.
5. **Reconcile:** apply review decisions and retain an audit trail.
6. **Evaluate:** compare first-pass predictions with manually reviewed values.

Automated source screening does not establish that every extracted claim is true.

## Architecture

The pipeline is implemented as separate Python modules:

| Module | Responsibility |
|---|---|
| `schema.py` | Pydantic models for evidence, source documents, application profiles, and research batches. |
| `source_discovery.py` | Finds documentation candidates, checks domain ownership, retries searches, and tracks discovery attempts. |
| `verify_sources.py` | Inspects URLs and assesses source relevance using document type, title, URL, and page content. |
| `extractor_v2.py` | Matches evidence to research fields, extracts structured claims, and scores MCP-specific sources. |
| `reconcile.py` | Applies manual review decisions, updates evidence, and preserves an audit trail. |
| `evaluate.py` | Compares first-pass values with manually reviewed decisions. |

Pydantic schemas provide structured data models. The workflow keeps discovery, source screening, extraction, human review, and evaluation as distinct stages.

## Research fields

- Authentication methods and credential requirements
- Free, trial, self-serve, or unclear access
- API types and breadth
- Webhook support
- MCP availability and setup evidence
- Pricing, rate limits, blockers, and evidence URLs

Unknown is not the same as unsupported. A blank webhook field means unknown, not false; a free product plan does not prove free API access.

## Setup

Tested with Python 3.10.12.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

## Run

Run commands from the project root.

```bash
python -m agent.source_discovery --help
python -m agent.verify_sources --help
python -m agent.extractor_v2 --help
python -m agent.reconcile
python -m agent.evaluate
python -m unittest discover -s tests -v
```

For extraction experiments, use a batch name so baseline files are not overwritten:

```bash
python -m agent.extractor_v2 --apps "Attio,HubSpot" --batch-name "sample_run"
```

To apply human review:

```bash
python -m agent.reconcile --write
```

## Data and limitations

The consolidated dataset contains 100 applications: 88 with extraction output and 12 retained with no eligible sources. One additional extracted application has zero evidence. There are 824 evidence entries across 87 applications.

The current reconciled profile records API keys for 46 applications, OAuth 2.0 for 27, personal access tokens for 9, and Basic authentication for 8. These counts overlap because an application can support multiple methods.

API breadth is moderate for 55 applications, broad for 18, narrow for 11, and unclear for 16. Webhooks are explicitly recorded as supported for 53 applications; 47 remain unknown.

The current MCP classification is official for 53 applications and unclear for 47. These classifications still need deeper claim-level validation.

All 100 buildability verdicts remain unclear. The current human review is a bounded validation pass, not final verification. A deeper pre-submission review should cover more categories, verify individual claims against primary documentation, and measure accuracy on a more balanced sample.

## Tests

The current regression suite contains 57 tests:

```bash
python -m unittest discover -s tests -v
```

## Reproducibility and safety

- Dependency versions are pinned in `requirements.txt`.
- Use dated batch names for experimental extraction runs.
- Back up generated CSV and JSONL files before rerunning commands that overwrite them.
- `reconcile --write` overwrites the human-reviewed CSV, JSONL, and reconciliation audit.
- Source discovery rewrites candidate, failure, and attempt files.
- Source verification rewrites its output while retaining existing records.
