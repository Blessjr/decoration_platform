from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from catalog.models import Service, ServiceCategory

from .models import Conversation, Message


class MessagingTests(TestCase):
    def setUp(self):
        self.cat = ServiceCategory.objects.create(name="Weddings")
        self.service = Service.objects.create(name="Wedding", category=self.cat, description="x")
        self.cli = User.objects.create_user("c", password="x12345678!", role="CLIENT", first_name="C", last_name="X", email="c@x.com")
        self.other = User.objects.create_user("c2", password="x12345678!", role="CLIENT", email="c2@x.com")
        self.owner = User.objects.create_user("o", password="x12345678!", role="OWNER", email="o@x.com")

    def test_client_starts_conversation_and_owner_replies(self):
        self.client.force_login(self.cli)
        r = self.client.post(reverse("messaging:start"), {"subject": "Help", "body": "Question about wedding"})
        self.assertEqual(r.status_code, 302)
        conv = Conversation.objects.get()
        self.assertEqual(conv.client, self.cli)
        self.assertEqual(conv.messages.count(), 1)
        # owner sees it
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(reverse("messaging:inbox")), "Question about wedding")
        self.client.post(reverse("messaging:send", args=[conv.pk]), {"body": "Happy to help"})
        self.assertEqual(Message.objects.filter(conversation=conv).count(), 2)

    def test_client_cannot_view_others_conversation(self):
        conv = Conversation.objects.create(client=self.other, subject="x")
        Message.objects.create(conversation=conv, sender=self.other, body="secret")
        self.client.force_login(self.cli)
        r = self.client.get(reverse("messaging:thread", args=[conv.pk]))
        self.assertEqual(r.status_code, 302)  # redirected, no access

    def test_messaging_requires_login(self):
        self.assertEqual(self.client.get(reverse("messaging:inbox")).status_code, 302)
