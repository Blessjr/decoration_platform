from django.test import TestCase
from django.urls import reverse

from .food_models import FoodCategory, FoodItem
from .models import KitchenUser


class FoodRenderCoverageTests(TestCase):
    databases = {"default", "kitchen"}

    def setUp(self):
        self.user = KitchenUser.objects.db_manager("kitchen").create_user("rendercustomer", password="x12345678!", email="render@x.com")
        self.owner = KitchenUser.objects.db_manager("kitchen").create_user("renderowner", password="x12345678!", email="render-owner@x.com", role="OWNER")
        self.admin = KitchenUser.objects.db_manager("kitchen").create_user("renderadmin", password="x12345678!", email="render-admin@x.com", role="ADMIN", is_superuser=True)
        category = FoodCategory.objects.using("kitchen").create(name="Render Category")
        self.meal = FoodItem.objects.using("kitchen").create(category=category, name="Render Meal", price=10, description="Render", is_available=True)

    def klogin(self, user):
        self.client.post(reverse("kitchen:kitchen_login"), {"username": user.username, "password": "x12345678!"})

    def test_remaining_public_account_owner_admin_policy_pages_render(self):
        public = [
            reverse("kitchen:landing"), reverse("kitchen:menu"), reverse("kitchen:menu") + "?q=Render",
            reverse("kitchen:food_detail", args=[self.meal.slug]), reverse("kitchen:food_category", args=[FoodCategory.objects.using("kitchen").get(name="Render Category").slug]),
            reverse("kitchen:special_offers"), reverse("kitchen:food_gallery"), reverse("kitchen:about"), reverse("kitchen:contact"), reverse("kitchen:faq"),
            reverse("kitchen:how_it_works"), reverse("kitchen:services"), reverse("kitchen:catering_services"), reverse("kitchen:professional_chefs"),
            reverse("kitchen:kitchen_login"), reverse("kitchen:kitchen_register"), reverse("kitchen:password_reset"), reverse("kitchen:password_reset_verify"),
            reverse("kitchen:booking_cancellation_policy"), reverse("kitchen:cancellation_policy"), reverse("kitchen:refund_policy"), reverse("kitchen:delivery_policy"),
            reverse("kitchen:privacy_policy"), reverse("kitchen:terms_conditions"), reverse("kitchen:terms"), reverse("kitchen:cookie_policy"),
        ]
        for url in public:
            with self.subTest(url=url): self.assertEqual(self.client.get(url).status_code, 200)

        self.klogin(self.user)
        customer = [
            reverse("kitchen:client_dashboard"), reverse("kitchen:cart"), reverse("kitchen:client_orders"),
            reverse("kitchen:order_tracking"), reverse("kitchen:food_favorites"), reverse("kitchen:client_favorites"), reverse("kitchen:food_reviews"), reverse("kitchen:client_reviews"),
            reverse("kitchen:food_notifications"), reverse("kitchen:food_support"), reverse("kitchen:kitchen_profile"), reverse("kitchen:food_profile"), reverse("kitchen:kitchen_change_password"),
        ]
        for url in customer:
            with self.subTest(url=url): self.assertEqual(self.client.get(url).status_code, 200)
        self.client.post(reverse("kitchen:kitchen_logout"))

        self.klogin(self.owner)
        owner = [
            reverse("kitchen:owner_dashboard"), reverse("kitchen:owner_meals"), reverse("kitchen:owner_kitchens"), reverse("kitchen:owner_meal_create"), reverse("kitchen:owner_kitchen_create"),
            reverse("kitchen:owner_meal_edit", args=[self.meal.pk]), 
            reverse("kitchen:owner_categories"), reverse("kitchen:owner_category_create"), reverse("kitchen:owner_orders"), reverse("kitchen:owner_bookings"), reverse("kitchen:owner_delivery"),
            reverse("kitchen:owner_clients"), reverse("kitchen:owner_reviews"), reverse("kitchen:owner_support"), reverse("kitchen:owner_promotions"), reverse("kitchen:owner_settings"),
            reverse("kitchen:owner_inventory"), reverse("kitchen:stock_movements"), reverse("kitchen:owner_recipe", args=[self.meal.pk]), reverse("kitchen:owner_reports"), reverse("kitchen:owner_gallery_manage"),
        ]
        for url in owner:
            with self.subTest(url=url): self.assertEqual(self.client.get(url).status_code, 200)
        self.client.post(reverse("kitchen:kitchen_logout"))

        self.klogin(self.admin)
        admin = [
            reverse("kitchen:admin_dashboard"), reverse("kitchen:admin_users"), reverse("kitchen:admin_permissions"), reverse("kitchen:admin_meals"), reverse("kitchen:admin_orders"),
            reverse("kitchen:admin_reviews"), reverse("kitchen:admin_promotions"), reverse("kitchen:admin_content"), reverse("kitchen:admin_settings"), reverse("kitchen:admin_reports"),
            reverse("kitchen:reports_export_csv", args=["orders"]), reverse("kitchen:audit_log"), reverse("kitchen:admin_system"), reverse("kitchen:admin_system"),
        ]
        for url in admin:
            with self.subTest(url=url): self.assertEqual(self.client.get(url).status_code, 200)
