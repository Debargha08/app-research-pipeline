import unittest

from agent.verify_sources import assess_relevance


class TestRelevanceAssessment(unittest.TestCase):

    def test_rejects_third_party_mcp_server_as_hubspot_evidence(self):
        score, signals = assess_relevance(
            "mcp_search",
            "Configure HubSpot's AI agent prompts with connected apps",
            "https://knowledge.hubspot.com/integrations/example",
            'You are connected to the G2 MCP Server. '
            'Query the G2 MCP Server for buyer intent signals.',
            app_name="HubSpot",
        )
        self.assertEqual(score, 0, signals)

    def test_rejects_navigation_only_oauth_as_pipedrive_auth_evidence(self):
        score, signals = assess_relevance(
            "auth_docs",
            "Pipedrive API Reference and Documentation",
            "https://developers.pipedrive.com/docs/api/v1/Deals",
            "Deals Persons Organizations OAuth 2.0 Webhooks "
            "Run in Postman. Deals represent ongoing sales.",
            app_name="Pipedrive",
        )
        self.assertEqual(score, 0, signals)

    def test_rejects_security_warning_as_attio_auth_evidence(self):
        score, signals = assess_relevance(
            "auth_docs",
            "Overview - Attio Docs",
            "https://docs.attio.com/docs/overview",
            "If you suspect a security issue, such as a leaked "
            "client secret or access token, email security.",
            app_name="Attio",
        )
        self.assertEqual(score, 0, signals)

    def test_rejects_bigin_mcp_mention_as_zoho_crm_evidence(self):
        score, signals = assess_relevance(
            "mcp_search",
            "Zoho CRM Pricing and Editions",
            "https://www.zoho.com/crm/zohocrm-pricing.html",
            "Bigin now supports MCP (Model Context Protocol), "
            "letting businesses connect CRM data with AI tools.",
            app_name="Zoho CRM",
        )
        self.assertEqual(score, 0, signals)

    def test_accepts_dealcloud_mcp_documentation_candidate(self):
        score, signals = assess_relevance(
            "mcp_search",
            "Docs - DealCloud API Docs",
            "https://api.docs.dealcloud.com/docs",
            "MCP Getting Started. AI Clients. Authentication. "
            "Available Tools. Custom MCP Servers.",
            app_name="DealCloud",
        )
        self.assertGreater(score, 0, signals)

    def test_accepts_explicit_api_oauth_authentication_documentation(self):
        score, signals = assess_relevance(
            "auth_docs",
            "OAuth 2.0 Authentication",
            "https://example.com/developers/oauth",
            "Authenticate API requests using OAuth 2.0. "
            "Obtain an access token and include it in the "
            "Authorization header.",
            app_name="Example",
        )
        self.assertGreater(score, 0, signals)


    def test_accepts_explicit_oauth_flow_documentation(self):
        score, signals = assess_relevance(
            "auth_docs",
            "Authorization",
            "https://example.com/docs/authorization",
            "HighLevel currently supports two types of authorization: "
            "Private Integration Token and OAuth 2.0 Flow. "
            "Use OAuth 2.0 Flow when developing a public integration.",
            app_name="HighLevel",
        )
        self.assertGreater(score, 0, signals)

    def test_accepts_sdk_documentation_with_oauth_credentials(self):
        score, signals = assess_relevance(
            "auth_docs",
            "HighLevel PHP SDK",
            "https://example.com/docs/sdk/php",
            "Initialize with OAuth credentials. Configure the client "
            "using clientId and clientSecret. The SDK handles automatic "
            "OAuth token rotation.",
            app_name="HighLevel",
        )
        self.assertGreater(score, 0, signals)

    def test_accepts_api_documentation_that_identifies_oauth_method(self):
        score, signals = assess_relevance(
            "auth_docs",
            "Podio API Documentation",
            "https://example.com/doc",
            "This API uses OAuth 2.0. Each request must be authorized "
            "with an OAuth access token.",
            app_name="Podio",
        )
        self.assertGreater(score, 0, signals)

    def test_rejects_unrelated_oauth_reference_in_api_navigation(self):
        score, signals = assess_relevance(
            "auth_docs",
            "Pipedrive API Reference",
            "https://example.com/api/deals",
            "API Reference Deals Persons Organizations OAuth 2.0 "
            "Webhooks Rate Limits. Use the deals endpoint to list deals.",
            app_name="Pipedrive",
        )
        self.assertEqual(score, 0, signals)


if __name__ == "__main__":
    unittest.main()
