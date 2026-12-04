import unittest

from agent.reconcile import (
    ALLOWED_REVIEW_STATUSES,
    remove_resolved_blockers,
    parse_value,
)


AUTH_BLOCKER = "Authentication method needs review."
API_BLOCKER = "API type needs review."
ACCESS_BLOCKER = "API credential access and pricing need direct verification."
MCP_BLOCKER = "Official MCP implementation not established."
WEBHOOK_BLOCKER = "Webhook support not established."


class TestBlockerResolution(unittest.TestCase):
    def assert_blocker_retained(self, field, value, blocker):
        record = {"blockers": [blocker]}
        remove_resolved_blockers(record, field, value)
        self.assertIn(blocker, record["blockers"])

    def assert_blocker_cleared(self, field, value, blocker):
        record = {"blockers": [blocker]}
        remove_resolved_blockers(record, field, value)
        self.assertNotIn(blocker, record["blockers"])

    def test_auth_methods_resolved_by_known_method(self):
        self.assert_blocker_cleared(
            "auth_methods", ["oauth2"], AUTH_BLOCKER
        )

    def test_auth_methods_unclear_retains_blocker(self):
        self.assert_blocker_retained(
            "auth_methods", ["unclear"], AUTH_BLOCKER
        )

    def test_api_types_resolved_by_known_type(self):
        self.assert_blocker_cleared(
            "api_types", ["REST", "GraphQL"], API_BLOCKER
        )

    def test_api_types_unclear_retains_blocker(self):
        self.assert_blocker_retained(
            "api_types", ["unclear"], API_BLOCKER
        )

    def test_unclear_mcp_retains_blocker(self):
        self.assert_blocker_retained(
            "mcp_status", "unclear", MCP_BLOCKER
        )

    def test_official_mcp_clears_blocker(self):
        self.assert_blocker_cleared(
            "mcp_status", "official", MCP_BLOCKER
        )

    def test_verified_webhook_support_clears_blocker(self):
        self.assert_blocker_cleared(
            "webhooks", True, WEBHOOK_BLOCKER
        )

    def test_verified_webhook_absence_clears_blocker(self):
        self.assert_blocker_cleared(
            "webhooks", False, WEBHOOK_BLOCKER
        )

    def test_unknown_webhook_status_retains_blocker(self):
        self.assert_blocker_retained(
            "webhooks", None, WEBHOOK_BLOCKER
        )

    def test_api_enabled_priced_plan_clears_access_blocker(self):
        value = (
            "Basic API access is available on the Unlimited plan "
            "($297/month)."
        )
        self.assert_blocker_cleared(
            "access_requirements", value, ACCESS_BLOCKER
        )

    def test_free_product_plan_does_not_clear_access_blocker(self):
        self.assert_blocker_retained(
            "access_requirements",
            "Free self-hosted plan; cloud API entitlement unconfirmed.",
            ACCESS_BLOCKER,
        )

    def test_trial_does_not_clear_access_blocker(self):
        self.assert_blocker_retained(
            "access_requirements",
            "14-day product trial; API availability unconfirmed.",
            ACCESS_BLOCKER,
        )

    def test_api_key_requirement_without_pricing_retains_blocker(self):
        self.assert_blocker_retained(
            "access_requirements",
            "An account is required to generate an API key.",
            ACCESS_BLOCKER,
        )

    def test_pricing_floor_does_not_clear_access_blocker(self):
        self.assert_blocker_retained(
            "pricing_floor", "$0", ACCESS_BLOCKER
        )

    def test_unrelated_blockers_are_preserved(self):
        other = "A separate unrelated blocker."
        record = {"blockers": [AUTH_BLOCKER, other]}
        remove_resolved_blockers(record, "auth_methods", ["oauth2"])
        self.assertEqual(record["blockers"], [other])


class TestReviewStatuses(unittest.TestCase):
    def test_all_known_review_statuses_are_allowed(self):
        expected = {
            "verified",
            "verified_with_scope",
            "verified_with_constraint",
            "corrected_false_positive",
            "verified_with_note",
            "corrected_availability",
            "needs_human",
        }
        self.assertEqual(ALLOWED_REVIEW_STATUSES, expected)

    def test_unknown_status_is_not_allowed(self):
        self.assertNotIn("approved", ALLOWED_REVIEW_STATUSES)
        self.assertNotIn("verified-ish", ALLOWED_REVIEW_STATUSES)


class TestParsing(unittest.TestCase):
    def test_list_values_are_parsed(self):
        self.assertEqual(
            parse_value("oauth2;api_key", "auth_methods", None),
            ["oauth2", "api_key"],
        )

    def test_boolean_false_is_preserved(self):
        self.assertIs(
            parse_value("false", "webhooks", None),
            False,
        )


if __name__ == "__main__":
    unittest.main()
