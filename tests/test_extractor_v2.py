import unittest

from agent.extractor_v2 import (
    is_api_reference_source,
    is_auth_evidence_source,
    pricing_source_matches_app,
    mcp_source_score,
)


def make_row(document_type, url, title=""):
    return {
        "document_type": document_type,
        "url": url,
        "final_url": url,
        "title": title,
        "page_title": title,
    }


class ExtractorSourceEligibilityTests(unittest.TestCase):
    def test_graphql_tutorial_excluded_from_api_claims(self):
        row = make_row(
            "api_reference",
            "https://www.twilio.com/en-us/blog/developers/community/"
            "graphql-api-python-flask-ariadne",
        )
        self.assertFalse(is_api_reference_source(row))

    def test_generic_docs_homepage_excluded(self):
        row = make_row("api_reference", "https://www.twilio.com/docs")
        self.assertFalse(is_api_reference_source(row))

    def test_specific_twilio_api_docs_retained(self):
        row = make_row(
            "api_reference",
            "https://www.twilio.com/docs/messaging/api",
        )
        self.assertTrue(is_api_reference_source(row))

    def test_ecwid_api_reference_retained(self):
        row = make_row(
            "api_reference",
            "https://api-docs.ecwid.com/api-reference",
        )
        self.assertTrue(is_api_reference_source(row))

    def test_linear_auth_docs_retained(self):
        row = make_row(
            "auth_docs",
            "https://linear.app/developers/oauth-2-0-authentication",
        )
        self.assertTrue(is_auth_evidence_source(row))

    def test_highlevel_sdk_auth_docs_retained(self):
        row = make_row(
            "auth_docs",
            "https://marketplace.gohighlevel.com/docs/sdk/"
            "GettingStartedSDK/index.html",
        )
        self.assertTrue(is_auth_evidence_source(row))

    def test_webhook_docs_excluded_from_auth_claims(self):
        row = make_row(
            "webhooks",
            "https://www.twilio.com/docs/events/webhook-quickstart",
        )
        self.assertFalse(is_auth_evidence_source(row))

    def test_sendgrid_pricing_not_attributed_to_twilio(self):
        row = make_row(
            "pricing_docs",
            "https://www.twilio.com/en-us/products/email-api/pricing",
            "Email API Pricing | Twilio",
        )
        self.assertFalse(
            pricing_source_matches_app("Twilio", row, "SendGrid Email API")
        )

    def test_regular_twilio_pricing_allowed(self):
        row = make_row(
            "pricing_docs",
            "https://www.twilio.com/en-us/pricing",
            "Twilio Pricing",
        )
        self.assertTrue(
            pricing_source_matches_app("Twilio", row, "Twilio pricing")
        )

    def test_other_app_pricing_not_filtered(self):
        row = make_row(
            "pricing_docs",
            "https://example.com/products/email-api/pricing",
            "Email API Pricing",
        )
        self.assertTrue(
            pricing_source_matches_app("Other App", row, "Email API pricing")
        )


if __name__ == "__main__":
    unittest.main()


class HighLevelSourceExceptionTests(unittest.TestCase):
    def test_highlevel_authorization_page_is_auth_source(self):
        row = make_row(
            "auth_docs",
            "https://marketplace.gohighlevel.com/docs/Authorization/"
            "authorization_doc/",
        )
        self.assertTrue(is_auth_evidence_source(row))

    def test_highlevel_private_integrations_page_is_auth_source(self):
        row = make_row(
            "auth_docs",
            "https://marketplace.gohighlevel.com/docs/Authorization/"
            "PrivateIntegrationsToken/",
        )
        self.assertTrue(is_auth_evidence_source(row))

    def test_highlevel_api_intro_is_api_reference_source(self):
        row = make_row(
            "api_reference",
            "https://marketplace.gohighlevel.com/docs/intro/index.html",
        )
        self.assertTrue(is_api_reference_source(row))


class HighLevelOAuthPatternTests(unittest.TestCase):
    def test_automatic_oauth_flow_wording_matches(self):
        import re
        from pathlib import Path

        source = Path("agent/extractor_v2.py").read_text(encoding="utf-8")
        match = re.search(
            r"oauth_pattern\s*=\s*\((.*?)\n\s*\)",
            source,
            re.S,
        )
        self.assertIsNotNone(match)
        pattern = "".join(
            re.findall(r'r"([^"]*)"', match.group(1))
        )
        self.assertIsNotNone(
            re.search(pattern, "automatic OAuth flows", re.I | re.S)
        )

    def test_legacy_api_key_wording_is_not_automatic_oauth(self):
        import re
        from pathlib import Path

        source = Path("agent/extractor_v2.py").read_text(encoding="utf-8")
        match = re.search(
            r"oauth_pattern\s*=\s*\((.*?)\n\s*\)",
            source,
            re.S,
        )
        self.assertIsNotNone(match)
        pattern = "".join(
            re.findall(r'r"([^"]*)"', match.group(1))
        )
        self.assertIsNone(
            re.search(pattern, "Legacy API keys are no longer maintained.", re.I | re.S)
        )


class MCPClassificationTests(unittest.TestCase):
    def setUp(self):
        from agent.extractor_v2 import classify_mcp_source
        self.classify = classify_mcp_source

    def row(self, kind="mcp_search", url="https://acme.example/docs/mcp"):
        return make_row(kind, url)

    def test_generic_mcp_mention_is_not_official(self):
        text = "Our platform supports integrations with MCP-compatible tools."
        self.assertIsNone(self.classify(self.row(), text, "Acme"))

    def test_server_claim_without_setup_is_not_official(self):
        text = "Acme provides an official MCP server for developers."
        self.assertIsNone(self.classify(self.row(), text, "Acme"))

    def test_server_with_setup_instructions_is_official(self):
        text = (
            "Acme provides an official MCP server. "
            "Install and configure the MCP server using the endpoint below."
        )
        self.assertEqual(self.classify(self.row(), text, "Acme"), "official")

    def test_third_party_klavis_mention_is_excluded(self):
        text = (
            "Acme MCP server is available. Configure the MCP server "
            "through Klavis integration."
        )
        self.assertIsNone(self.classify(self.row(), text, "Acme"))

    def test_beta_not_live_is_unavailable(self):
        text = "MCP servers are in beta and not live yet."
        self.assertEqual(self.classify(self.row(), text, "Acme"), "unavailable")

    def test_front_admin_mcp_announcement_with_set_up_is_official(self):
        row = self.row(
            url="https://community.front.com/api-news-updates-40"
        )
        text = (
            "Front is opening the beta for the Admin MCP server. "
            "Front admins can now set up and manage Front by chatting "
            "with an AI assistant."
        )
        self.assertEqual(self.classify(row, text, "Front"), "official")

    def test_front_old_user_discussion_is_excluded(self):
        row = self.row(
            url="https://community.front.com/developer-discussion-39"
        )
        text = (
            "Is anyone working on creating an MCP server for FrontApp? "
            "Configure an MCP server with this endpoint."
        )
        self.assertIsNone(self.classify(row, text, "Front"))

    def test_generic_docs_homepage_is_not_mcp_evidence(self):
        row = self.row(kind="api_reference", url="https://acme.example/docs")
        text = (
            "Official MCP server. Install and configure the MCP server."
        )
        self.assertIsNone(self.classify(row, text, "Acme"))


class MCPSourceRankingTests(unittest.TestCase):
    def test_discord_server_directory_is_penalized(self):
        row = make_row(
            "mcp_search",
            "https://discord.com/servers/mcp-community",
            "MCP Community",
        )
        self.assertLess(mcp_source_score(row, "MCP server", "Discord"), 0)

    def test_jira_rovo_a2a_is_penalized(self):
        row = make_row(
            "mcp_search",
            "https://developer.atlassian.com/rovo-a2a/",
            "Rovo A2A",
        )
        self.assertLess(mcp_source_score(row, "MCP server", "Jira"), 0)

    def test_zendesk_academy_is_penalized(self):
        row = make_row(
            "mcp_search",
            "https://academy.zendesk.com/mcp-guide",
            "MCP guide",
        )
        self.assertLess(mcp_source_score(row, "MCP server", "Zendesk"), 0)

    def test_stripe_customer_story_is_penalized(self):
        row = make_row(
            "mcp_search",
            "https://stripe.com/customers/example",
            "MCP customer story",
        )
        self.assertLess(mcp_source_score(row, "MCP server", "Stripe"), 0)

    def test_dedicated_mcp_docs_score_well(self):
        row = make_row(
            "mcp_search",
            "https://docs.acme.example/mcp-server",
            "MCP Server",
        )
        text = "Install and configure the MCP server using this endpoint."
        self.assertGreaterEqual(mcp_source_score(row, text, "Acme"), 8)
