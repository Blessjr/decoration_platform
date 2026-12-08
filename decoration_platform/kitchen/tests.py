from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

from .food_models import (
    DeliveryZone,
    FoodCategory,
    FoodItem,
    FoodReview,
    Invoice,
    Order,
    OrderItem,
    Payment,
    Refund,
)
from .models import KitchenUser


class KitchenFoodOrderingTests(TestCase):
    databases = {"default", "kitchen"}
    password = "x12345678!"

    def setUp(self):
        self.customer = KitchenUser.objects.db_manager("kitchen").create_user("foodcustomer", password=self.password, role="CLIENT", email="customer@x.com", first_name="Food", last_name="Customer")
        self.owner = KitchenUser.objects.db_manager("kitchen").create_user("kitchenowner", password=self.password, role="OWNER", email="owner@x.com", first_name="Kitchen", last_name="Owner")
        self.admin = KitchenUser.objects.db_manager("kitchen").create_user("kitchenadmin", password=self.password, role="ADMIN", is_superuser=True, email="admin@x.com")
        self.category = FoodCategory.objects.using("kitchen").create(name="African Cuisine", description="Professional kitchen-published meals")
        self.meal = FoodItem.objects.using("kitchen").create(category=self.category, name="Exotic Chicken", slug="exotic-chicken", short_description="Professionally prepared chicken", description="Owner-written meal description", ingredients="Chicken + recorded spices", allergens="No allergen check supplied", price=Decimal("25.00"), preparation_minutes=30, portion_size="One serving", is_available=True, is_featured=True)
        self.zone = DeliveryZone.objects.using("kitchen").create(name="City delivery", fee=Decimal("5.00"), minimum_order=Decimal("0.00"), is_active=True)

    def klogin(self, user):
        self.client.post(reverse("kitchen:kitchen_login"), {"username": user.username, "password": self.password})

    def klogout(self):
        self.client.post(reverse("kitchen:kitchen_logout"))

    def test_public_food_home_menu_detail_category_and_no_invented_claims(self):
        response = self.client.get(reverse("kitchen:landing"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "IMMA'S EXOTIC KITCHEN")
        self.assertContains(response, "Online food ordering + delivery")
        self.assertNotContains(response, "kitchen rental")
        self.assertNotContains(response, "chef booking")
        self.client.get(reverse("kitchen:menu"), {"q": "Chicken"})
        menu = self.client.get(reverse("kitchen:menu"), {"q": "Chicken"})
        self.assertContains(menu, self.meal.name)
        self.assertContains(menu, "$25")
        detail = self.client.get(reverse("kitchen:food_detail", args=[self.meal.slug]))
        self.assertContains(detail, "Ingredients")
        self.assertContains(detail, "Food allergens + dietary information")
        self.assertContains(detail, "Special preparation instructions")
        category = self.client.get(reverse("kitchen:food_category", args=[self.category.slug]))
        self.assertContains(category, self.meal.name)

    def test_single_login_routes_customer_owner_and_admin_roles(self):
        login = self.client.get(reverse("kitchen:kitchen_login"))
        form_start = login.content.decode().index('<form method="post" class="signup-form">')
        form_end = login.content.decode().index("</form>", form_start)
        form = login.content.decode()[form_start:form_end]
        self.assertEqual(form.count('type="submit"'), 1)
        self.assertContains(login, ">Log in</button>")
        self.assertNotIn('name="dashboard"', form)
        for user, destination in [(self.customer, reverse("kitchen:client_dashboard")), (self.owner, reverse("kitchen:owner_dashboard")), (self.admin, reverse("kitchen:admin_dashboard"))]:
            with self.subTest(role=user.role):
                self.klogout()
                response = self.client.post(reverse("kitchen:kitchen_login"), {"username": user.username, "password": self.password})
                self.assertRedirects(response, destination, fetch_redirect_response=False)

    def test_registration_is_customer_or_owner_never_admin(self):
        response = self.client.post(reverse("kitchen:kitchen_register"), {
            "username": "newfoodcustomer", "first_name": "New", "last_name": "Customer", "email": "new@x.com", "phone": "",
            "password1": self.password, "password2": self.password, "registration_role": "ADMIN", "agree_terms": "on",
        })
        # Invalid choice must not provision an admin; no account is created.
        self.assertEqual(response.status_code, 200)
        self.assertFalse(KitchenUser.objects.using("kitchen").filter(username="newfoodcustomer").exists())

    def test_cart_checkout_order_payment_invoice_receipt_tracking_and_reorder(self):
        self.klogin(self.customer)
        added = self.client.post(reverse("kitchen:cart_add", args=[self.meal.slug]), {"quantity": "2", "instructions": "No extra spice", "allergy_notes": "Peanut allergy"})
        self.assertEqual(added.status_code, 302)
        cart = self.client.get(reverse("kitchen:cart"))
        self.assertContains(cart, self.meal.name)
        self.assertContains(cart, "$50")
        checkout = self.client.post(reverse("kitchen:checkout"), {
            "customer_name": "Food Customer", "customer_email": "customer@x.com", "customer_phone": "", "order_type": "PICKUP",
            "payment_method": "PAY_ON_PICKUP", "accept_terms": "on", "scheduled_for": "", "discount_code": "", "saved_address": "", "save_address": "",
        })
        self.assertEqual(checkout.status_code, 302, checkout.context["form"].errors if checkout.context else checkout.content)
        order = Order.objects.using("kitchen").get(customer=self.customer)
        self.assertEqual(order.total, Decimal("50.00"))
        self.assertEqual(order.status, Order.Status.PENDING)
        self.assertEqual(order.payment_status, Order.PaymentStatus.UNPAID)
        self.assertEqual(order.items.count(), 1)
        item = order.items.get()
        self.assertEqual(item.quantity, 2)
        self.assertEqual(item.customization["allergy_notes"], "Peanut allergy")
        payment = Payment.objects.using("kitchen").get(order=order)
        self.assertEqual(payment.status, Payment.Status.UNPAID)
        invoice = Invoice.objects.using("kitchen").get(order=order)
        self.assertTrue(invoice.invoice_number)
        confirmation = self.client.get(reverse("kitchen:order_confirmation", args=[order.order_number]))
        self.assertContains(confirmation, order.order_number)
        self.assertContains(confirmation, "No payment success is inferred")
        tracking = self.client.get(reverse("kitchen:order_detail", args=[order.order_number]))
        self.assertContains(tracking, order.order_number)
        receipt = self.client.get(reverse("kitchen:order_receipt", args=[order.order_number]))
        self.assertContains(receipt, order.order_number)
        invoice_page = self.client.get(reverse("kitchen:invoice", args=[order.order_number]))
        self.assertContains(invoice_page, invoice.invoice_number)
        download = self.client.get(reverse("kitchen:receipt_download", args=[order.order_number]))
        self.assertIn("attachment", download["Content-Disposition"])
        history = self.client.get(reverse("kitchen:client_orders"))
        self.assertContains(history, order.order_number)
        # Return the just-ordered meal to cart if still orderable.
        reorder = self.client.post(reverse("kitchen:order_again", args=[order.order_number]))
        self.assertRedirects(reorder, reverse("kitchen:cart"), fetch_redirect_response=False)

    def test_order_lifecycle_verified_review_reply_moderation_and_refund_records(self):
        self.klogin(self.customer)
        self.client.post(reverse("kitchen:cart_add", args=[self.meal.slug]), {"quantity": "1"})
        self.client.post(reverse("kitchen:checkout"), {"customer_name": "Food Customer", "order_type": "PICKUP", "payment_method": "PAY_ON_PICKUP", "accept_terms": "on", "customer_email": "customer@x.com", "customer_phone": "", "scheduled_for": "", "discount_code": "", "saved_address": "", "save_address": ""})
        order = Order.objects.using("kitchen").get(customer=self.customer)
        self.klogout(); self.klogin(self.owner)
        for action in ["accept", "preparing", "ready", "complete"]:
            response = self.client.post(reverse("kitchen:owner_order_action", args=[order.order_number, action]), {"owner_response": ""})
            self.assertEqual(response.status_code, 302)
        order.refresh_from_db(using="kitchen")
        self.assertEqual(order.status, Order.Status.COMPLETED)
        self.client.post(reverse("kitchen:owner_order_payment", args=[order.order_number, "paid"]), {"reference": "offline-check"})
        order.refresh_from_db(using="kitchen"); self.assertEqual(order.payment_status, Order.PaymentStatus.PAID)
        payment = Payment.objects.using("kitchen").filter(order=order).order_by("-created_at").first(); self.assertEqual(payment.status, Payment.Status.PAID)
        self.client.post(reverse("kitchen:owner_order_refund", args=[order.order_number]), {"amount": "5.00", "reason": "Partial offline refund record", "status": "REQUESTED"})
        self.assertEqual(Refund.objects.using("kitchen").filter(order=order).count(), 1)
        self.klogout(); self.klogin(self.customer)
        reviewed = self.client.post(reverse("kitchen:review_create", args=[self.meal.slug]), {"order_number": order.order_number, "rating": "5", "comment": "Excellent verified meal", "delivery_rating": "4"})
        self.assertEqual(reviewed.status_code, 302)
        review = FoodReview.objects.using("kitchen").get(meal=self.meal, customer=self.customer, order=order)
        self.assertTrue(review.is_verified_purchase)
        self.klogout(); self.klogin(self.owner)
        self.client.post(reverse("kitchen:owner_review_reply", args=[review.pk]), {"owner_reply": "Thank you"})
        self.client.post(reverse("kitchen:owner_review_toggle", args=[review.pk, "visible"]), {})
        review.refresh_from_db(using="kitchen"); self.assertEqual(review.owner_reply, "Thank you"); self.assertFalse(review.is_visible)

    def test_owner_meal_category_and_order_management_pages(self):
        self.klogin(self.owner)
        created = self.client.post(reverse("kitchen:owner_meal_create"), {"name": "New Meal", "category": str(self.category.pk), "short_description": "New", "description": "Owner-published", "ingredients": "", "allergens": "", "dietary_preferences": "", "price": "15.00", "promotional_price": "", "preparation_minutes": "20", "portion_size": "", "spice_levels": "mild", "scheduled_days": "", "is_available": "on"})
        self.assertEqual(created.status_code, 302, created.context["form"].errors if created.context else created.content)
        self.assertTrue(FoodItem.objects.using("kitchen").filter(name="New Meal").exists())
        meal = FoodItem.objects.using("kitchen").get(name="New Meal")
        self.client.post(reverse("kitchen:owner_meal_toggle", args=[meal.pk, "sold_out"]), {})
        meal.refresh_from_db(using="kitchen"); self.assertTrue(meal.is_sold_out)
        self.assertEqual(self.client.get(reverse("kitchen:owner_meals")).status_code, 200)
        self.assertEqual(self.client.get(reverse("kitchen:owner_categories")).status_code, 200)
        self.assertEqual(self.client.get(reverse("kitchen:owner_orders")).status_code, 200)
        self.assertEqual(self.client.get(reverse("kitchen:owner_inventory")).status_code, 200)
        self.assertEqual(self.client.get(reverse("kitchen:owner_reports")).status_code, 200)

    def test_admin_dashboard_user_management_content_system_and_csv_reports(self):
        self.klogin(self.admin)
        self.assertEqual(self.client.get(reverse("kitchen:admin_dashboard")).status_code, 200)
        self.assertEqual(self.client.get(reverse("kitchen:admin_users")).status_code, 200)
        self.assertEqual(self.client.get(reverse("kitchen:admin_permissions")).status_code, 200)
        self.assertEqual(self.client.get(reverse("kitchen:admin_content")).status_code, 200)
        self.assertEqual(self.client.get(reverse("kitchen:admin_system")).status_code, 200)
        report = self.client.get(reverse("kitchen:reports_export", args=["orders"]))
        self.assertEqual(report.status_code, 200)
        self.assertEqual(report["Content-Type"], "text/csv; charset=utf-8")
        create = self.client.post(reverse("kitchen:admin_user_create"), {"username": "admincreated", "email": "created@x.com", "role": "OWNER", "password": self.password})
        self.assertEqual(create.status_code, 302)
        created = KitchenUser.objects.using("kitchen").get(username="admincreated"); self.assertEqual(created.role, "OWNER"); self.assertTrue(created.check_password(self.password))

    def test_dashboard_permissions_and_no_kitchen_rental_or_booking_routes(self):
        self.klogin(self.customer)
        self.assertEqual(self.client.get(reverse("kitchen:client_dashboard")).status_code, 200)
        self.assertEqual(self.client.get(reverse("kitchen:owner_dashboard")).status_code, 403)
        self.assertEqual(self.client.get(reverse("kitchen:admin_dashboard")).status_code, 403)
        for name in ["kitchen_list", "booking_create", "kitchen_booking", "owner_booking_action", "owner_booking_detail", "kitchen_rental"]:
            with self.subTest(route=name): self.assertRaises(NoReverseMatch, reverse, name)
            # Kitchen namespace removed kitchen-rental routes as well.
        for name in ["kitchen:kitchen_booking", "kitchen:kitchen_list", "kitchen:booking_create", "kitchen:owner_booking_action", "kitchen:owner_booking_detail"]:
            with self.subTest(route=name): self.assertRaises(NoReverseMatch, reverse, name)


class KitchenSeparateDbSyncTests(TestCase):
    databases = {"default", "kitchen"}

    def test_registration_decoration_provisions_kitchen(self):
        from accounts.models import User
        u = User.objects.create_user("sharedcli", password="x12345678!", role="CLIENT", email="shared@x.com", first_name="S", last_name="C"); u.save()
        from kitchen.sync import sync_to_kitchen
        sync_to_kitchen(u, source="decoration")
        k = KitchenUser.objects.using("kitchen").get(username="sharedcli"); self.assertTrue(k.check_password("x12345678!")); self.assertEqual(k.email, "shared@x.com"); self.assertTrue(User.objects.filter(username="sharedcli").exists())

    def test_kitchen_registration_provisions_decoration_and_independent_db(self):
        from accounts.models import User
        k = KitchenUser(username="kitchenonly", email="k@x.com", first_name="K", last_name="O"); k.set_password("x12345678!"); k.save(using="kitchen")
        from kitchen.sync import sync_to_decoration
        sync_to_decoration(k, source="kitchen"); shared = User.objects.using("default").get(username="kitchenonly"); self.assertTrue(shared.check_password("x12345678!")); self.assertEqual(shared.email, "k@x.com")
        self.assertNotEqual(KitchenUser.objects.using("kitchen").count(), 0)
