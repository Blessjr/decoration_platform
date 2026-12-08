from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify


KITCHEN_USER = "kitchen.KitchenUser"


class FoodCategory(models.Model):
    name = models.CharField(max_length=120, unique=True)
    slug = models.SlugField(max_length=160, unique=True, blank=True)
    description = models.TextField(blank=True)
    image = models.ImageField(upload_to="kitchen/categories/", blank=True, null=True)
    is_active = models.BooleanField(default=True, db_index=True)
    ordering = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("ordering", "name")

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)[:160]
        super().save(*args, **kwargs)


class FoodExtra(models.Model):
    class Kind(models.TextChoices):
        EXTRA = "EXTRA", "Extra or topping"
        SIDE = "SIDE", "Side dish"
        COMBO = "COMBO", "Combination"

    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.EXTRA)
    price = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"), validators=[MinValueValidator(0)])
    is_available = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("kind", "name")
        constraints = [models.UniqueConstraint(fields=["name", "kind"], name="kitchen_foodextra_name_kind_uniq")]

    def __str__(self):
        return self.name


class FoodItem(models.Model):
    category = models.ForeignKey(FoodCategory, on_delete=models.PROTECT, related_name="meals")
    name = models.CharField(max_length=180)
    slug = models.SlugField(max_length=220, unique=True, blank=True)
    short_description = models.CharField(max_length=280, blank=True)
    description = models.TextField(blank=True)
    ingredients = models.TextField(blank=True)
    allergens = models.TextField(blank=True, help_text="Food allergens; state when no allergen check has been completed.")
    dietary_preferences = models.CharField(max_length=240, blank=True, help_text="e.g. vegetarian, vegan, halal, gluten-free, dairy-free, nut-free.")
    price = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    promotional_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)])
    image = models.ImageField(upload_to="kitchen/meals/", blank=True, null=True)
    preparation_minutes = models.PositiveIntegerField(default=15)
    portion_size = models.CharField(max_length=120, blank=True)
    spice_levels = models.CharField(max_length=120, blank=True, default="mild,medium,hot", help_text="Comma-separated choices offered for this meal.")
    is_available = models.BooleanField(default=True, db_index=True)
    is_sold_out = models.BooleanField(default=False, db_index=True)
    is_featured = models.BooleanField(default=False, db_index=True)
    is_best_selling = models.BooleanField(default=False, db_index=True)
    is_chef_special = models.BooleanField(default=False, db_index=True)
    scheduled_days = models.CharField(max_length=120, blank=True, help_text="e.g. Monday,Wednesday,Friday; blank means no recorded restriction.")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)
    extras = models.ManyToManyField(FoodExtra, blank=True, related_name="meals")

    class Meta:
        ordering = ("name",)

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)[:220]
        super().save(*args, **kwargs)

    @property
    def current_price(self):
        if self.promotional_price is not None and self.promotional_price < self.price:
            return self.promotional_price
        return self.price

    @property
    def has_promotion(self):
        return self.promotional_price is not None and self.promotional_price < self.price

    @property
    def orderable(self):
        return self.is_available and not self.is_sold_out

    @property
    def spice_choices(self):
        return [choice.strip() for choice in self.spice_levels.split(",") if choice.strip()]

    def get_absolute_url(self):
        return reverse("kitchen:food_detail", args=[self.slug])


class FoodVariation(models.Model):
    meal = models.ForeignKey(FoodItem, on_delete=models.CASCADE, related_name="variations")
    name = models.CharField(max_length=120, help_text="Meal size, portion, or variation.")
    price_adjustment = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    is_available = models.BooleanField(default=True)
    ordering = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ("ordering", "name")
        constraints = [models.UniqueConstraint(fields=["meal", "name"], name="kitchen_foodvariation_meal_name_uniq")]

    def __str__(self):
        return f"{self.meal} · {self.name}"


class FoodCombo(models.Model):
    name = models.CharField(max_length=180)
    slug = models.SlugField(max_length=220, unique=True, blank=True)
    short_description = models.CharField(max_length=280, blank=True)
    description = models.TextField(blank=True)
    price = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    image = models.ImageField(upload_to="kitchen/combos/", blank=True, null=True)
    items = models.ManyToManyField(FoodItem, blank=True, related_name="combos")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("name",)

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)[:220]
        super().save(*args, **kwargs)


class SavedAddress(models.Model):
    customer = models.ForeignKey(KITCHEN_USER, on_delete=models.CASCADE, related_name="food_addresses")
    label = models.CharField(max_length=80, default="Home")
    recipient_name = models.CharField(max_length=150, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    address_line1 = models.CharField(max_length=255)
    address_line2 = models.CharField(max_length=255, blank=True)
    city = models.CharField(max_length=120, blank=True)
    state = models.CharField(max_length=120, blank=True)
    postal_code = models.CharField(max_length=30, blank=True)
    country = models.CharField(max_length=120, blank=True)
    instructions = models.TextField(blank=True)
    is_default = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-is_default", "-created_at")


class CustomerPreference(models.Model):
    customer = models.OneToOneField(KITCHEN_USER, on_delete=models.CASCADE, related_name="food_preferences")
    notify_order_updates = models.BooleanField(default=True)
    notify_email = models.BooleanField(default=True)
    notify_sms = models.BooleanField(default=False, help_text="Recorded preference; SMS delivery isn't enabled.")
    notify_promotions = models.BooleanField(default=False)
    dietary_preferences = models.TextField(blank=True)
    allergies = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class DeliveryZone(models.Model):
    name = models.CharField(max_length=120, unique=True)
    description = models.TextField(blank=True)
    coverage_area = models.TextField(blank=True)
    fee = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"), validators=[MinValueValidator(0)])
    minimum_order = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"), validators=[MinValueValidator(0)])
    free_delivery_threshold = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)])
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("name",)


class Discount(models.Model):
    class Kind(models.TextChoices):
        PERCENTAGE = "PERCENTAGE", "Percentage discount"
        FIXED = "FIXED", "Fixed-value discount"

    name = models.CharField(max_length=160)
    code = models.CharField(max_length=60, unique=True)
    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.PERCENTAGE)
    value = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    minimum_order = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"), validators=[MinValueValidator(0)])
    maximum_uses = models.PositiveIntegerField(null=True, blank=True)
    uses = models.PositiveIntegerField(default=0)
    starts_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("name",)

    def __str__(self):
        return self.code

    def is_usable(self, subtotal=Decimal("0.00")):
        now = timezone.now()
        return bool(
            self.is_active
            and self.code
            and subtotal >= self.minimum_order
            and (not self.starts_at or self.starts_at <= now)
            and (not self.expires_at or self.expires_at >= now)
            and (self.maximum_uses is None or self.uses < self.maximum_uses)
        )


class FoodBusinessSettings(models.Model):
    business_name = models.CharField(max_length=180, default="IMMA'S EXOTIC KITCHEN")
    description = models.TextField(blank=True)
    logo = models.ImageField(upload_to="kitchen/branding/", blank=True, null=True)
    photos = models.ImageField(upload_to="kitchen/branding/", blank=True, null=True)
    contact_email = models.EmailField(blank=True)
    contact_phone = models.CharField(max_length=30, blank=True)
    address = models.TextField(blank=True)
    operating_hours = models.TextField(blank=True)
    opening_time = models.TimeField(null=True, blank=True)
    closing_time = models.TimeField(null=True, blank=True)
    order_availability = models.BooleanField(default=True)
    accepts_pickup = models.BooleanField(default=True)
    accepts_delivery = models.BooleanField(default=True)
    accepts_cash_on_delivery = models.BooleanField(default=True)
    accepts_pay_on_pickup = models.BooleanField(default=True)
    delivery_speed_options = models.CharField(max_length=120, blank=True, default="standard,immediate")
    scheduled_ordering = models.BooleanField(default=True)
    tax_rate = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0.00"), validators=[MinValueValidator(0), MaxValueValidator(100)], help_text="Percentage; no rate is invented.")
    delivery_fee = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"), validators=[MinValueValidator(0)])
    minimum_order = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"), validators=[MinValueValidator(0)])
    free_delivery_threshold = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)])
    delivery_zones = models.TextField(blank=True)
    social_media_links = models.JSONField(default=list, blank=True)
    announcement = models.TextField(blank=True)
    homepage_content = models.JSONField(default=dict, blank=True)
    privacy_policy = models.TextField(blank=True)
    terms_conditions = models.TextField(blank=True)
    refund_policy = models.TextField(blank=True)
    delivery_policy = models.TextField(blank=True)
    cancellation_policy = models.TextField(blank=True)
    food_hygiene = models.TextField(blank=True)
    food_allergen_information = models.TextField(blank=True)
    maintenance_mode = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "Food business settings"

    @classmethod
    def current(cls):
        obj, _ = cls.objects.using("kitchen").get_or_create(pk=1, defaults={"business_name": "IMMA'S EXOTIC KITCHEN"})
        return obj


class FoodBanner(models.Model):
    title = models.CharField(max_length=180)
    subtitle = models.TextField(blank=True)
    image = models.ImageField(upload_to="kitchen/banners/", blank=True, null=True)
    link_url = models.CharField(max_length=300, blank=True)
    link_text = models.CharField(max_length=80, blank=True)
    is_active = models.BooleanField(default=True)
    starts_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    ordering = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("ordering", "-created_at")


class FoodFAQ(models.Model):
    question = models.CharField(max_length=300)
    answer = models.TextField()
    category = models.CharField(max_length=120, blank=True)
    is_active = models.BooleanField(default=True)
    ordering = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("ordering", "id")
        verbose_name = "Food FAQ"


class FoodGalleryItem(models.Model):
    title = models.CharField(max_length=180, blank=True)
    caption = models.TextField(blank=True)
    image = models.ImageField(upload_to="kitchen/gallery/")
    meal = models.ForeignKey(FoodItem, null=True, blank=True, on_delete=models.SET_NULL, related_name="gallery_items")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-id")


class Order(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        ACCEPTED = "ACCEPTED", "Accepted"
        REJECTED = "REJECTED", "Rejected / declined"
        CONFIRMED = "CONFIRMED", "Confirmed"
        PREPARING = "PREPARING", "Preparing"
        READY = "READY", "Ready"
        READY_FOR_PICKUP = "READY_FOR_PICKUP", "Ready for pickup"
        DISPATCHED = "DISPATCHED", "Dispatched"
        COMPLETED = "COMPLETED", "Completed"
        CANCELLED = "CANCELLED", "Cancelled"

    class PaymentStatus(models.TextChoices):
        UNPAID = "UNPAID", "Unpaid"
        PENDING = "PENDING", "Pending"
        PAID = "PAID", "Paid"
        FAILED = "FAILED", "Failed"
        REFUNDED = "REFUNDED", "Refunded"
        PARTIALLY_REFUNDED = "PARTIALLY_REFUNDED", "Partially refunded"

    class PaymentMethod(models.TextChoices):
        CASH_ON_DELIVERY = "CASH_ON_DELIVERY", "Cash on delivery"
        PAY_ON_PICKUP = "PAY_ON_PICKUP", "Payment on pickup"
        ONLINE = "ONLINE", "Online payment"
        CARD = "CARD", "Debit / credit card"
        MOBILE_WALLET = "MOBILE_WALLET", "Mobile wallet"

    class OrderType(models.TextChoices):
        DELIVERY = "DELIVERY", "Delivery"
        PICKUP = "PICKUP", "Collection / pickup"

    customer = models.ForeignKey(KITCHEN_USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="food_orders")
    order_number = models.CharField(max_length=32, unique=True, blank=True)
    customer_name = models.CharField(max_length=180)
    customer_email = models.EmailField(blank=True)
    customer_phone = models.CharField(max_length=30, blank=True)
    order_type = models.CharField(max_length=12, choices=OrderType.choices, default=OrderType.DELIVERY)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.PENDING, db_index=True)
    payment_status = models.CharField(max_length=24, choices=PaymentStatus.choices, default=PaymentStatus.UNPAID, db_index=True)
    payment_method = models.CharField(max_length=24, choices=PaymentMethod.choices, default=PaymentMethod.CASH_ON_DELIVERY)
    subtotal = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    delivery_fee = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    tax = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    discount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    total = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    discount_code = models.CharField(max_length=60, blank=True)
    discount_applied = models.ForeignKey(Discount, null=True, blank=True, on_delete=models.SET_NULL, related_name="orders")
    delivery_zone = models.ForeignKey(DeliveryZone, null=True, blank=True, on_delete=models.SET_NULL, related_name="orders")
    delivery_address = models.TextField(blank=True)
    delivery_instructions = models.TextField(blank=True)
    delivery_speed = models.CharField(max_length=40, blank=True)
    scheduled_for = models.DateTimeField(null=True, blank=True)
    owner_response = models.TextField(blank=True)
    cancellation_reason = models.TextField(blank=True)
    assigned_staff = models.ForeignKey(KITCHEN_USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="assigned_food_orders")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at", "-id")
        indexes = [models.Index(fields=["status", "created_at"]), models.Index(fields=["payment_status", "created_at"])]

    def __str__(self):
        return f"{self.order_number or self.pk} · {self.customer_name}"

    @property
    def is_cancelled_or_rejected(self):
        return self.status in (self.Status.CANCELLED, self.Status.REJECTED)


class OrderItem(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    meal = models.ForeignKey(FoodItem, null=True, blank=True, on_delete=models.SET_NULL, related_name="order_items")
    meal_name = models.CharField(max_length=180)
    category_name = models.CharField(max_length=120, blank=True)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    quantity = models.PositiveIntegerField(default=1, validators=[MinValueValidator(1)])
    customization = models.JSONField(default=dict, blank=True)
    instructions = models.TextField(blank=True)
    line_total = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("id",)


class OrderStatusHistory(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="status_history")
    status = models.CharField(max_length=24, choices=Order.Status.choices)
    note = models.TextField(blank=True)
    changed_by = models.ForeignKey(KITCHEN_USER, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ("created_at", "id")
        verbose_name_plural = "Order status history"


class Payment(models.Model):
    class Status(models.TextChoices):
        UNPAID = "UNPAID", "Unpaid"
        PENDING = "PENDING", "Pending"
        PAID = "PAID", "Paid"
        FAILED = "FAILED", "Failed"
        REFUNDED = "REFUNDED", "Refunded"
        PARTIALLY_REFUNDED = "PARTIALLY_REFUNDED", "Partially refunded"

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="payments")
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0)])
    method = models.CharField(max_length=24, choices=Order.PaymentMethod.choices)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.UNPAID, db_index=True)
    reference = models.CharField(max_length=120, blank=True)
    provider = models.CharField(max_length=80, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-id")


class Invoice(models.Model):
    order = models.OneToOneField(Order, on_delete=models.CASCADE, related_name="invoice")
    invoice_number = models.CharField(max_length=32, unique=True)
    issued_at = models.DateTimeField(default=timezone.now)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ("-issued_at", "-id")


class Refund(models.Model):
    class Status(models.TextChoices):
        REQUESTED = "REQUESTED", "Requested"
        PENDING = "PENDING", "Pending"
        REFUNDED = "REFUNDED", "Refunded"
        REJECTED = "REJECTED", "Rejected"
        FAILED = "FAILED", "Failed"

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="refunds")
    payment = models.ForeignKey(Payment, null=True, blank=True, on_delete=models.SET_NULL, related_name="refunds")
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0)])
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.REQUESTED, db_index=True)
    reason = models.TextField(blank=True)
    requested_by = models.ForeignKey(KITCHEN_USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="requested_food_refunds")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class FoodReview(models.Model):
    meal = models.ForeignKey(FoodItem, on_delete=models.CASCADE, related_name="reviews")
    customer = models.ForeignKey(KITCHEN_USER, on_delete=models.CASCADE, related_name="food_reviews")
    order = models.ForeignKey(Order, null=True, blank=True, on_delete=models.SET_NULL, related_name="reviews")
    rating = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(5)], db_index=True)
    comment = models.TextField(blank=True)
    photo = models.ImageField(upload_to="kitchen/reviews/", blank=True, null=True)
    delivery_rating = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(5)], null=True, blank=True)
    is_verified_purchase = models.BooleanField(default=False, db_index=True)
    is_visible = models.BooleanField(default=True, db_index=True)
    is_reported = models.BooleanField(default=False, db_index=True)
    owner_reply = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at", "-id")
        constraints = [models.UniqueConstraint(fields=["meal", "customer", "order"], name="kitchen_foodreview_meal_customer_order_uniq")]


class FoodFavorite(models.Model):
    customer = models.ForeignKey(KITCHEN_USER, on_delete=models.CASCADE, related_name="food_favorites")
    meal = models.ForeignKey(FoodItem, on_delete=models.CASCADE, related_name="favorites")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["customer", "meal"], name="kitchen_foodfavorite_customer_meal_uniq")]
        ordering = ("-created_at", "-id")


class Ingredient(models.Model):
    name = models.CharField(max_length=160, unique=True)
    unit = models.CharField(max_length=30, default="unit")
    quantity = models.DecimalField(max_digits=12, decimal_places=3, default=Decimal("0.000"), validators=[MinValueValidator(0)])
    reorder_level = models.DecimalField(max_digits=12, decimal_places=3, default=Decimal("0.000"), validators=[MinValueValidator(0)])
    unit_cost = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"), validators=[MinValueValidator(0)])
    expiry_date = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("name",)

    @property
    def is_low_stock(self):
        return self.quantity <= self.reorder_level


class Supplier(models.Model):
    name = models.CharField(max_length=180, unique=True)
    contact_name = models.CharField(max_length=150, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=30, blank=True)
    address = models.TextField(blank=True)
    notes = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)


class RecipeIngredient(models.Model):
    meal = models.ForeignKey(FoodItem, on_delete=models.CASCADE, related_name="recipe_ingredients")
    ingredient = models.ForeignKey(Ingredient, on_delete=models.PROTECT, related_name="recipe_usage")
    quantity = models.DecimalField(max_digits=12, decimal_places=3, validators=[MinValueValidator(0)])

    class Meta:
        constraints = [models.UniqueConstraint(fields=["meal", "ingredient"], name="kitchen_recipeingredient_meal_ingredient_uniq")]


class StockMovement(models.Model):
    class Kind(models.TextChoices):
        PURCHASE = "PURCHASE", "Stock purchase"
        CONSUMPTION = "CONSUMPTION", "Meal consumption"
        WASTE = "WASTE", "Damaged or wasted"
        DAMAGE = "DAMAGE", "Damaged"
        ADJUSTMENT = "ADJUSTMENT", "Adjustment"
        RETURN = "RETURN", "Return"

    ingredient = models.ForeignKey(Ingredient, on_delete=models.CASCADE, related_name="stock_movements")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    quantity = models.DecimalField(max_digits=12, decimal_places=3, validators=[MinValueValidator(0)])
    note = models.TextField(blank=True)
    supplier = models.ForeignKey(Supplier, null=True, blank=True, on_delete=models.SET_NULL)
    created_by = models.ForeignKey(KITCHEN_USER, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ("-created_at", "-id")


class DeliveryAssignment(models.Model):
    class Status(models.TextChoices):
        ASSIGNED = "ASSIGNED", "Assigned"
        PICKED_UP = "PICKED_UP", "Picked up"
        ON_THE_WAY = "ON_THE_WAY", "On the way"
        DELIVERED = "DELIVERED", "Delivered"
        UNDELIVERED = "UNDELIVERED", "Unsuccessful delivery"
        CANCELLED = "CANCELLED", "Cancelled"

    order = models.OneToOneField(Order, on_delete=models.CASCADE, related_name="delivery_assignment")
    delivery_personnel = models.ForeignKey(KITCHEN_USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="kitchen_delivery_assignments")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ASSIGNED, db_index=True)
    assigned_at = models.DateTimeField(default=timezone.now)
    picked_up_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)
    cash_collected = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"), validators=[MinValueValidator(0)])
    delivery_earnings = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"), validators=[MinValueValidator(0)])

    class Meta:
        ordering = ("-assigned_at", "-id")


class FoodContactMessage(models.Model):
    customer = models.ForeignKey(KITCHEN_USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="food_contact_messages")
    name = models.CharField(max_length=180)
    email = models.EmailField()
    phone = models.CharField(max_length=30, blank=True)
    order_number = models.CharField(max_length=32, blank=True)
    kind = models.CharField(max_length=40, default="SUPPORT")
    subject = models.CharField(max_length=200)
    message = models.TextField()
    is_resolved = models.BooleanField(default=False, db_index=True)
    owner_response = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at", "-id")


class FoodNewsletter(models.Model):
    email = models.EmailField(unique=True)
    name = models.CharField(max_length=180, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at", "-id")


class FoodAuditEvent(models.Model):
    actor = models.ForeignKey(KITCHEN_USER, null=True, blank=True, on_delete=models.SET_NULL, related_name="food_audit_events")
    action = models.CharField(max_length=120)
    object_type = models.CharField(max_length=120, blank=True)
    object_id = models.CharField(max_length=80, blank=True)
    summary = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ("-created_at", "-id")
