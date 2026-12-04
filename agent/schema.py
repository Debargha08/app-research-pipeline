from typing import Literal, Optional
from pydantic import BaseModel, Field, ConfigDict

AuthMethod = Literal[
    "oauth2", "api_key", "basic", "bearer_token",
    "personal_access_token", "other", "unclear"
]

SelfServeStatus = Literal[
    "free", "free_trial", "paid_plan_required",
    "admin_approval", "partner_gated", "contact_sales", "unclear"
]

MCPStatus = Literal["official", "community", "none_found", "unclear"]

BuildabilityVerdict = Literal[
    "ready", "ready_with_constraints", "needs_outreach",
    "not_buildable", "unclear"
]


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field_name: str
    url: str
    snippet: str = Field(min_length=5)
    source_type: Literal[
        "official_docs", "official_pricing", "official_api_reference",
        "official_blog", "official_github", "community", "other"
    ]
    verified: bool = False


class SourceDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    app_name: str
    document_type: Literal[
        "auth_docs", "pricing_docs", "api_reference", "mcp_search", "other"
    ]
    url: str
    title: Optional[str] = None
    content: str = ""
    fetched: bool = False
    fetch_error: Optional[str] = None


class AppResearch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    app_name: str
    category: str
    description: str
    auth_methods: list[AuthMethod] = Field(default_factory=list)
    auth_notes: Optional[str] = None
    self_serve_status: SelfServeStatus = "unclear"
    access_requirements: Optional[str] = None
    pricing_floor: Optional[str] = None
    api_types: list[Literal["REST", "GraphQL", "Other"]] = Field(default_factory=list)
    api_breadth: Literal["narrow", "moderate", "broad", "unclear"] = "unclear"
    api_capabilities: list[str] = Field(default_factory=list)
    mcp_status: MCPStatus = "unclear"
    mcp_url: Optional[str] = None
    agent_skills: list[str] = Field(default_factory=list)
    rate_limits: Optional[str] = None
    webhooks: Optional[bool] = None
    docs_quality: Literal["excellent", "good", "limited", "poor", "unclear"] = "unclear"
    verdict: BuildabilityVerdict = "unclear"
    blockers: list[str] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    needs_human: bool = False
    verification_status: Literal[
        "not_checked", "verified", "flagged", "needs_human"
    ] = "not_checked"
    verification_notes: list[str] = Field(default_factory=list)


class ResearchBatch(BaseModel):
    results: list[AppResearch] = Field(default_factory=list)
