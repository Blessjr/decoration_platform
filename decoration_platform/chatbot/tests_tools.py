"""Tests for real-AI function-calling tools: per-role permissions + safety guarantees."""
from django.test import TestCase

from accounts.models import User
from catalog.models import Service, ServiceCategory

from . import tools


class ToolPermissionTests(TestCase):
    def setUp(self):
        self.cat = ServiceCategory.objects.create(name="Weddings")
        self.service = Service.objects.create(name="Wedding Hall Decoration", category=self.cat, description="x", starting_price=4500)
        self.client = User.objects.create_user("c", password="x12345678!", role="CLIENT")
        self.owner = User.objects.create_user("o", password="x12345678!", role="OWNER")
        self.admin = User.objects.create_user("a", password="x12345678!", role="ADMIN")

    def test_public_tools_available_to_anonymous(self):
        self.assertTrue(any(t["name"] == "list_services" for t in tools.anthropic_tools(None)))
        self.assertTrue(tools.execute_tool("check_price", {"service_id": self.service.pk}, None)["price"] == "4500.00")

    def test_no_invented_price_and_price_on_request(self):
        s = Service.objects.create(name="X", category=self.cat, description="x", starting_price=None)
        r = tools.execute_tool("check_price", {"service_id": s.pk}, None)
        self.assertIsNone(r["price"])
        self.assertEqual(r["display"], "price on request")
        r2 = tools.execute_tool("check_price", {"service_id": 999999}, None)
        self.assertEqual(r2["error"], "service not found")

    def test_no_auto_confirm_or_payment_tools(self):
        for name in ("confirm_booking", "create_booking", "accept_booking", "decline_booking", "make_payment",
                     "payment", "refund", "cancel_booking", "set_price", "update_price", "send_message"):
            self.assertEqual(tools.execute_tool(name, {}, self.owner).get("error"), "not permitted for your role")

    def test_prepare_booking_request_is_draft_only(self):
        r = tools.execute_tool("prepare_booking_request",
                               {"service_id": self.service.pk, "event_date": "2030-01-01", "event_location": "X"},
                               self.client)
        self.assertIn("draft", r)
        self.assertIn("NOTHING has been created, confirmed, or charged", r["next_steps"])
        from bookings.models import Booking
        self.assertEqual(Booking.objects.count(), 0)

    def test_client_scoped_tools_not_available_to_owner_anon(self):
        self.assertEqual(tools.execute_tool("list_my_bookings", {}, None).get("error"), "not permitted for your role")
        self.assertEqual(tools.execute_tool("list_my_bookings", {}, self.owner).get("error"), "not permitted for your role")

    def test_owner_tools_require_owner(self):
        self.assertEqual(tools.execute_tool("owner_overview", {}, self.client).get("error"), "not permitted for your role")
        self.assertEqual(tools.execute_tool("owner_overview", {}, self.owner).get("total"), 0)
        self.assertTrue(tools.execute_tool("owner_overview", {}, self.admin))  # admin ok

    def test_superadmin_tools_require_admin(self):
        self.assertEqual(tools.execute_tool("platform_overview", {}, self.owner).get("error"), "not permitted for your role")
        self.assertEqual(tools.execute_tool("platform_overview", {}, self.client).get("error"), "not permitted for your role")
        self.assertIn("users", tools.execute_tool("platform_overview", {}, self.admin))
        self.assertEqual(tools.execute_tool("list_users", {}, self.owner).get("error"), "not permitted for your role")
        self.assertTrue(tools.execute_tool("list_users", {}, self.admin)["users"])

    def test_role_specific_tool_lists(self):
        names_anon = {t["name"] for t in tools.anthropic_tools(None)}
        names_client = {t["name"] for t in tools.anthropic_tools(self.client)}
        names_owner = {t["name"] for t in tools.anthropic_tools(self.owner)}
        names_admin = {t["name"] for t in tools.anthropic_tools(self.admin)}
        self.assertNotIn("owner_overview", names_anon)
        self.assertNotIn("platform_overview", names_owner)
        self.assertIn("list_my_bookings", names_client)
        self.assertIn("owner_overview", names_owner)
        self.assertIn("platform_overview", names_admin)
        # openai shape
        self.assertEqual(tools.openai_tools(self.admin)[0]["type"], "function")
