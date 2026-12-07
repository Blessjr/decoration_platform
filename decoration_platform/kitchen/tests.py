from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User

from .models import KitchenBooking, KitchenReview, KitchenSpace


class KitchenSpaceTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user("kowner", password="x12345678!", role="OWNER", email="ko@x.com", first_name="Kitchen", last_name="Owner")
        self.cook = User.objects.create_user("cook", password="x12345678!", role="OWNER", email="cook@x.com")
        self.client_user = User.objects.create_user("kclient", password="x12345678!", role="CLIENT", email="kc@x.com")
        self.admin = User.objects.create_user("kadmin", password="x12345678!", role="ADMIN", is_superuser=True)

    def make_kitchen(self, **kw):
        defaults = dict(owner=self.owner, name="Chef Lab", category=KitchenSpace.Category.COMMERCIAL,
                        description="Professional kitchen", short_description="Kitchen", location="Dallas, TX",
                        capacity=20, cooking_stations=4, hourly_price=100, is_published=True)
        defaults.update(kw)
        return KitchenSpace.objects.create(**defaults)

    def test_nav_and_landing_page(self):
        home = self.client.get(reverse("core:home")).content.decode()
        self.assertIn("Imma's Exortic Kitchen", home)
        r = self.client.get(reverse("kitchen:landing"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Professional Kitchen Space Platform")
        self.assertContains(r, "Kitchen rental + food services")
        self.assertContains(r, "Owner / Cook")
        self.assertContains(r, "Administrator")

    def test_public_list_detail_and_filters(self):
        k = self.make_kitchen()
        r = self.client.get(reverse("kitchen:list"), {"q": "Chef", "category": "COMMERCIAL"})
        self.assertContains(r, k.name)
        d = self.client.get(reverse("kitchen:detail", args=[k.pk]))
        self.assertContains(d, "Rent this kitchen")
        self.assertContains(d, "Book Now")

    def test_owner_crud_publish_unpublish_delete(self):
        self.client.force_login(self.owner)
        r = self.client.post(reverse("kitchen:owner_kitchen_create"), {
            "name": "Bakery Kitchen", "category": "BAKERY", "description": "Professional bakery",
            "location": "Dallas, TX", "cooking_stations": "3", "discount_percent": "10",
            "additional_service_charge": "0", "security_deposit": "0", "hourly_price": "90",
            "is_published": "on",
        })
        self.assertEqual(r.status_code, 302)
        k = KitchenSpace.objects.get(name="Bakery Kitchen")
        self.assertTrue(k.is_published)
        self.client.post(reverse("kitchen:owner_kitchen_toggle", args=[k.pk]))
        k.refresh_from_db(); self.assertFalse(k.is_published)
        self.client.post(reverse("kitchen:owner_kitchen_toggle", args=[k.pk]))
        k.refresh_from_db(); self.assertTrue(k.is_published)
        self.client.post(reverse("kitchen:owner_kitchen_delete", args=[k.pk]))
        self.assertFalse(KitchenSpace.objects.filter(pk=k.pk).exists())

    def test_owner_cannot_edit_other_kitchen(self):
        k = self.make_kitchen(owner=self.cook)
        self.client.force_login(self.owner)
        r = self.client.get(reverse("kitchen:owner_kitchen_edit", args=[k.pk]))
        self.assertEqual(r.status_code, 403)

    def test_booking_conflict_and_owner_decision(self):
        k = self.make_kitchen()
        self.client.force_login(self.client_user)
        start = timezone.now() + timedelta(days=1)
        start = start.replace(microsecond=0, second=0)
        end = start + timedelta(hours=2)
        # datetime-local needs naive local
        payload = {"starts_at": start.astimezone(timezone.get_current_timezone()).replace(tzinfo=None).isoformat(timespec="minutes"),
                   "ends_at": end.astimezone(timezone.get_current_timezone()).replace(tzinfo=None).isoformat(timespec="minutes"),
                   "num_users": "4", "activities": "Cooking", "requirements": ""}
        r = self.client.post(reverse("kitchen:booking_create", args=[k.pk]), payload)
        self.assertEqual(r.status_code, 302)
        b = KitchenBooking.objects.get()
        self.assertEqual(b.status, KitchenBooking.Status.PENDING)
        self.assertEqual(b.kitchen, k)
        # conflict
        r2 = self.client.post(reverse("kitchen:booking_create", args=[k.pk]), payload)
        self.assertContains(r2, "already reserved", status_code=200)
        self.assertEqual(KitchenBooking.objects.count(), 1)
        # owner accepts
        self.client.force_login(self.owner)
        self.client.post(reverse("kitchen:owner_booking_action", args=[b.pk, "accept"]), {"owner_response": "See you"})
        b.refresh_from_db(); self.assertEqual(b.status, KitchenBooking.Status.CONFIRMED)
        # cancel
        self.client.post(reverse("kitchen:owner_booking_action", args=[b.pk, "cancel"]))
        b.refresh_from_db(); self.assertEqual(b.status, KitchenBooking.Status.CANCELLED)

    def test_review_and_owner_reply(self):
        k = self.make_kitchen()
        self.client.force_login(self.client_user)
        self.client.post(reverse("kitchen:review_create", args=[k.pk]), {
            "rating": "5", "comment": "Excellent kitchen", "kitchen_cleanliness": "5",
            "equipment_quality": "5", "owner_professionalism": "5",
        })
        review = KitchenReview.objects.get(kitchen=k, client=self.client_user)
        self.assertEqual(review.rating, 5)
        self.client.force_login(self.owner)
        self.client.post(reverse("kitchen:owner_review_reply", args=[review.pk]), {"owner_reply": "Thank you!"})
        review.refresh_from_db(); self.assertEqual(review.owner_reply, "Thank you!")

    def test_dashboards_render_and_permissions(self):
        k = self.make_kitchen()
        self.client.force_login(self.client_user)
        self.assertEqual(self.client.get(reverse("kitchen:client_dashboard")).status_code, 200)
        self.assertEqual(self.client.get(reverse("kitchen:owner_dashboard")).status_code, 403)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(reverse("kitchen:owner_dashboard")).status_code, 200)
        self.assertEqual(self.client.get(reverse("kitchen:admin_dashboard")).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("kitchen:admin_dashboard")).status_code, 200)
        self.assertTrue(k)
