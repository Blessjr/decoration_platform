import uuid
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from bookings.models import Booking, Review
from catalog.models import Service
from core.models import Notification


class BookingFlowTests(TestCase):
    def setUp(self):
        self.client_user = User.objects.create_user("cli", password="pw12345!x", role="CLIENT", email="c@x.com")
        self.other = User.objects.create_user("other", password="pw12345!x", role="CLIENT")
        self.owner = User.objects.create_user("own", password="pw12345!x", role="OWNER", email="o@x.com")
        self.service = Service.objects.create(name="Hall Deco", description="x", starting_price=1000)
        self.future = timezone.localdate() + timedelta(days=10)

    def book(self, **kw):
        data = {"event_date": self.future, "event_location": "Yaoundé", "event_type": "Wedding"}
        data.update(kw)
        return self.client.post(reverse("client_portal:booking_create", args=[self.service.pk]), data)

    def test_full_flow_book_accept_complete_review(self):
        self.client.force_login(self.client_user)
        r = self.book()
        b = Booking.objects.get()
        self.assertRedirects(r, reverse("client_portal:booking_detail", args=[b.pk]))
        self.assertEqual(b.status, "PENDING")
        self.assertTrue(Notification.objects.filter(user=self.owner, message__contains="New booking").exists())

        self.client.force_login(self.owner)
        r = self.client.post(reverse("owner_portal:booking_decide", args=[b.pk]),
                             {"action": "accept", "message": "See you!", "quoted_price": "1500"})
        b.refresh_from_db()
        self.assertEqual((b.status, str(b.quoted_price), b.owner_response), ("ACCEPTED", "1500.00", "See you!"))
        self.assertTrue(Notification.objects.filter(user=self.client_user, message__contains="accepted").exists())

        self.client.post(reverse("owner_portal:booking_complete", args=[b.pk]))
        b.refresh_from_db()
        self.assertEqual(b.status, "COMPLETED")

        self.client.force_login(self.client_user)
        r = self.client.post(reverse("client_portal:review_create", args=[self.service.pk]),
                             {"rating": 5, "comment": "Wonderful work!"})
        rev = Review.objects.get()
        self.assertTrue(rev.is_verified)
        self.assertEqual(rev.booking, b)
        self.assertIn("Wonderful work!", self.client.get(reverse("core:reviews")).content.decode())

    def test_owner_can_decline_with_reason(self):
        self.client.force_login(self.client_user)
        self.book()
        b = Booking.objects.get()
        self.client.force_login(self.owner)
        self.client.post(reverse("owner_portal:booking_decide", args=[b.pk]), {"action": "decline", "message": "Fully booked"})
        b.refresh_from_db()
        self.assertEqual(b.status, "REJECTED")
        self.assertEqual(b.owner_response, "Fully booked")

    def test_cannot_decide_twice(self):
        b = Booking.objects.create(client=self.client_user, service=self.service, event_date=self.future, event_location="x")
        self.client.force_login(self.owner)
        self.client.post(reverse("owner_portal:booking_decide", args=[b.pk]), {"action": "accept"})
        self.client.post(reverse("owner_portal:booking_decide", args=[b.pk]), {"action": "decline"})
        b.refresh_from_db()
        self.assertEqual(b.status, "ACCEPTED")

    def test_same_idempotency_key_creates_only_one_booking(self):
        self.client.force_login(self.client_user)
        key = str(uuid.uuid4())
        data = {
            "event_date": self.future,
            "event_location": "Yaoundé",
            "event_type": "Wedding",
            "idempotency_key": key,
        }
        self.client.post(reverse("client_portal:booking_create", args=[self.service.pk]), data)
        retry = self.client.post(reverse("client_portal:booking_create", args=[self.service.pk]), data)
        booking = Booking.objects.get(idempotency_key=key)
        self.assertRedirects(
            retry, reverse("client_portal:booking_detail", args=[booking.pk])
        )
        self.assertEqual(Booking.objects.filter(idempotency_key=key).count(), 1)

    def test_database_rejects_negative_money_and_zero_guests(self):
        for field, value in (("budget", -1), ("quoted_price", -1), ("guest_count", 0)):
            with self.assertRaises(IntegrityError), transaction.atomic():
                Booking.objects.create(
                    client=self.client_user,
                    service=self.service,
                    event_date=self.future,
                    event_location="x",
                    **{field: value},
                )

    def test_past_date_rejected(self):
        self.client.force_login(self.client_user)
        self.book(event_date=timezone.localdate() - timedelta(days=1))
        self.assertEqual(Booking.objects.count(), 0)

    def test_anonymous_must_login_to_book(self):
        r = self.book()
        self.assertEqual(r.status_code, 302)
        self.assertIn("/accounts/login/", r["Location"])
        self.assertEqual(Booking.objects.count(), 0)

    def test_client_sees_only_own_bookings(self):
        b = Booking.objects.create(client=self.other, service=self.service, event_date=self.future, event_location="x")
        self.client.force_login(self.client_user)
        self.assertEqual(self.client.get(reverse("client_portal:booking_detail", args=[b.pk])).status_code, 404)
        self.client.post(reverse("client_portal:booking_cancel", args=[b.pk]))
        b.refresh_from_db()
        self.assertEqual(b.status, "PENDING")

    def test_client_can_cancel_own_open_booking(self):
        b = Booking.objects.create(client=self.client_user, service=self.service, event_date=self.future, event_location="x")
        self.client.force_login(self.client_user)
        self.client.post(reverse("client_portal:booking_cancel", args=[b.pk]))
        b.refresh_from_db()
        self.assertEqual(b.status, "CANCELLED")

    def test_one_review_per_client_per_service_and_unverified_without_booking(self):
        self.client.force_login(self.other)
        for _ in range(2):
            self.client.post(reverse("client_portal:review_create", args=[self.service.pk]), {"rating": 4, "comment": "Looks good"})
        rev = Review.objects.get()
        self.assertFalse(rev.is_verified)

    def test_hidden_review_not_public_and_owner_reply_shown(self):
        rev = Review.objects.create(service=self.service, client=self.other, rating=3, comment="Okay-ish service")
        self.client.force_login(self.owner)
        self.client.post(reverse("owner_portal:review_reply", args=[rev.pk]), {"owner_reply": "Thanks for the feedback"})
        self.assertIn("Thanks for the feedback", self.client.get(reverse("core:reviews")).content.decode())
        self.client.post(reverse("owner_portal:review_toggle", args=[rev.pk]))
        self.assertNotIn("Okay-ish service", self.client.get(reverse("core:reviews")).content.decode())
