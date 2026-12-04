import json
from unittest import mock

from django.test import Client, TestCase, override_settings
from django.urls import reverse

from catalog.models import Service
from chatbot import engine
from chatbot.models import FAQ, ChatMessage
from core.models import SiteSettings


class ChatbotTests(TestCase):
    def setUp(self):
        Service.objects.create(name="Wedding Hall Decoration", description="Full hall", starting_price=450000)
        FAQ.objects.create(question="Do you travel outside the city?", answer="Yes, we travel for a small fee.")
        self.url = reverse("chatbot:reply")

    def ask(self, text, client=None):
        c = client or self.client
        return c.post(self.url, json.dumps({"message": text}), content_type="application/json")

    def test_faq_answer(self):
        r = self.ask("Can you travel to another city?")
        self.assertEqual(r.json()["reply"], "Yes, we travel for a small fee.")

    def test_service_answer_has_booking_link(self):
        data = self.ask("Do you do wedding decoration?").json()
        self.assertEqual(data["source"], "service")
        self.assertTrue(any("book" in l["url"] for l in data["links"]))

    def test_price_intent_lists_prices(self):
        self.assertIn("450,000", self.ask("how much do you charge?").json()["reply"])

    def test_services_intent_answers_widget_chip(self):
        data = self.ask("What services do you offer?").json()
        self.assertEqual(data["source"], "intent")
        self.assertIn("Wedding Hall Decoration", data["reply"])

    def test_fallback_and_logging(self):
        r = self.ask("blorp zxcv")
        self.assertEqual(r.json()["source"], "fallback")
        self.assertEqual(ChatMessage.objects.filter(role="user").count(), 1)
        self.assertEqual(ChatMessage.objects.filter(role="bot").count(), 1)

    def test_empty_and_bad_json(self):
        self.assertEqual(self.ask("   ").status_code, 400)
        r = self.client.post(self.url, "{bad", content_type="application/json")
        self.assertEqual(r.status_code, 400)

    def test_html_is_stripped(self):
        self.ask("<script>alert(1)</script> hello")
        self.assertNotIn("<script>", ChatMessage.objects.filter(role="user").first().text)

    def test_get_not_allowed_and_csrf_enforced(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)
        strict = Client(enforce_csrf_checks=True)
        self.assertEqual(self.ask("hello", strict).status_code, 403)

    @override_settings(CHATBOT_RATE_LIMIT_PER_MINUTE=2)
    def test_rate_limit(self):
        self.ask("hello"); self.ask("hello")
        self.assertEqual(self.ask("hello").status_code, 429)

    def test_disabled_bot(self):
        s = SiteSettings.load(); s.chatbot_enabled = False; s.save()
        self.assertEqual(self.ask("hello").status_code, 503)
        self.assertNotContains(self.client.get(reverse("core:home")), 'id="chatbot"')

    def test_widget_present_on_home(self):
        self.assertContains(self.client.get(reverse("core:home")), 'id="chatbot"')

    @override_settings(ANTHROPIC_API_KEY="test-key")
    def test_ai_used_when_key_set_and_falls_back_on_error(self):
        with mock.patch.object(engine, "_post_json", return_value={"content": [{"type": "text", "text": "AI says hi"}]}) as m:
            data = self.ask("hello there").json()
            self.assertEqual((data["reply"], data["source"]), ("AI says hi", "ai"))
            payload = m.call_args[0][2]
            self.assertIn("Wedding Hall Decoration", payload["system"])
            self.assertEqual(payload["messages"][-1]["role"], "user")
        with mock.patch.object(engine, "_post_json", side_effect=OSError("down")):
            self.assertEqual(self.ask("Can you travel?").json()["source"], "faq")


class ManagementTests(TestCase):
    def test_only_owner_or_admin_manage_faqs(self):
        from accounts.models import User
        c = User.objects.create_user("c", password="x12345678!", role="CLIENT")
        o = User.objects.create_user("o", password="x12345678!", role="OWNER")
        self.client.force_login(c)
        self.assertEqual(self.client.get(reverse("chatbot:manage")).status_code, 302)
        self.client.force_login(o)
        r = self.client.post(reverse("chatbot:manage"), {"question": "Q?", "answer": "A.", "is_active": "on"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(FAQ.objects.count(), 1)


class TiedServiceTests(TestCase):
    def test_lists_all_matching_services_instead_of_guessing(self):
        from catalog.models import ServiceCategory
        cat = ServiceCategory.objects.create(name="Weddings")
        Service.objects.create(name="Wedding Hall Decoration", category=cat, description="x", starting_price=450000)
        Service.objects.create(name="Bridal Table", category=cat, description="x", starting_price=150000)
        reply = engine.answer("How much does a wedding cost?")["reply"]
        self.assertIn("Wedding Hall Decoration", reply)
        self.assertIn("Bridal Table", reply)
