"""python manage.py seed_demo  — fills the site with demo accounts, services, pictures, bookings and reviews.

Safe to run more than once. Use --reset to wipe demo content first.

The demo password is generated randomly per run and printed once; it is never a
fixed value in the source. Because this command creates a superuser and known
usernames, it refuses to run with DEBUG=False unless --force is passed.
"""
import io
import random
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from django.utils.crypto import get_random_string
from PIL import Image, ImageDraw, ImageFilter

from accounts.models import User
from bookings.models import Booking, Review
from catalog.models import PortfolioItem, Service, ServiceCategory
from chatbot.models import FAQ
from core.models import SiteSettings

PALETTES = [("#f6d5c8", "#c2703d"), ("#dfe8d6", "#5c7f4c"), ("#e3d9f0", "#6b4fa0"), ("#f7e6b8", "#b8860b"),
            ("#d4e6f1", "#2e6c99"), ("#f3d3dd", "#b0476a")]


def make_image(title, seed, size=(1200, 900)):
    """Generate a soft, text-free gradient placeholder (replace with real photos from the owner dashboard).

    The picture is atmosphere only: a duotone wash, blurred light blooms and a
    gentle vignette. Titles live in the surrounding markup, never in the image.
    """
    rnd = random.Random(seed)
    top, bottom = PALETTES[seed % len(PALETTES)]
    w, h = size
    c1 = tuple(int(top[i:i + 2], 16) for i in (1, 3, 5))
    c2 = tuple(int(bottom[i:i + 2], 16) for i in (1, 3, 5))

    # Diagonal duotone wash.
    img = Image.new("RGB", size)
    d = ImageDraw.Draw(img)
    for y in range(h):
        t = y / max(h - 1, 1)
        d.line([(0, y), (w, y)], fill=tuple(int(c1[k] * (1 - t) + c2[k] * t) for k in range(3)))

    # Blurred light blooms give the image depth without drawing shapes over content.
    bloom = Image.new("RGBA", size, (0, 0, 0, 0))
    bd = ImageDraw.Draw(bloom)
    for _ in range(9):
        r = rnd.randint(int(w * .10), int(w * .28))
        x, y = rnd.randint(-r // 2, w), rnd.randint(-r // 2, h)
        bd.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 255, rnd.randint(16, 38)))
    bloom = bloom.filter(ImageFilter.GaussianBlur(int(w * .045)))
    img = Image.alpha_composite(img.convert("RGBA"), bloom)

    # A handful of thin concentric rings read as abstract decor, never as text.
    rings = Image.new("RGBA", size, (0, 0, 0, 0))
    rd = ImageDraw.Draw(rings)
    cx, cy = rnd.randint(int(w * .22), int(w * .78)), rnd.randint(int(h * .18), int(h * .62))
    for i in range(rnd.randint(3, 5)):
        r = int(w * rnd.uniform(.10, .30))
        ox, oy = rnd.randint(-int(w * .18), int(w * .18)), rnd.randint(-int(h * .14), int(h * .14))
        rd.ellipse(
            [cx + ox - r, cy + oy - r, cx + ox + r, cy + oy + r],
            outline=(255, 255, 255, rnd.randint(42, 96)),
            width=max(2, int(w * rnd.uniform(.0016, .0042))),
        )
    r = int(w * rnd.uniform(.16, .24))
    rd.ellipse([w * .70 - r, h * .30 - r, w * .70 + r, h * .30 + r], fill=(255, 255, 255, 14))
    rings = rings.filter(ImageFilter.GaussianBlur(1.6))
    img = Image.alpha_composite(img, rings)

    # One soft diagonal highlight.
    sweep = Image.new("RGBA", size, (0, 0, 0, 0))
    ImageDraw.Draw(sweep).polygon(
        [(w * .58, 0), (w * .80, 0), (w * .30, h), (w * .06, h)],
        fill=(255, 255, 255, 20),
    )
    img = Image.alpha_composite(img, sweep.filter(ImageFilter.GaussianBlur(int(w * .06))))

    # Vignette keeps the edges quiet under overlaid captions.
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).ellipse([-w * .18, -h * .28, w * 1.18, h * 1.28], fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(int(w * .12)))
    img = Image.composite(img, Image.alpha_composite(img, Image.new("RGBA", size, (22, 18, 14, 74))), mask)

    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=84)
    return ContentFile(buf.getvalue())


def real_image(rel, seed, size=(1200, 900)):
    """Return the crawled photo at ``rel`` under ``settings.SEED_MEDIA_ROOT``.

    Missing files fall back to the generated gradient placeholder, so tests and
    fresh checkouts without the crawl still seed cleanly. The image is fully
    loaded before returning (``format``/``width`` stay readable on the handle).
    """
    path = Path(settings.SEED_MEDIA_ROOT) / rel
    if path.is_file():
        img = Image.open(path)
    else:
        img = Image.open(io.BytesIO(make_image(rel, seed, size).read()))
    img.load()
    return img


def image_content(img, name, max_size=None):
    """Encode a PIL image as a named JPEG ContentFile for FileField assignment."""
    out = img.copy()
    if max_size:
        out.thumbnail(max_size)
    buf = io.BytesIO()
    out.convert("RGB").save(buf, "JPEG", quality=88, optimize=True)
    return ContentFile(buf.getvalue(), name=name)


class Command(BaseCommand):
    help = "Create demo users, services, gallery items, bookings, reviews and FAQs."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Delete existing demo content first (not users)")
        parser.add_argument("--password", help="Password for the demo accounts (default: a random one, printed once)")
        parser.add_argument("--force", action="store_true",
                            help="Allow running with DEBUG=False (the environment must be disposable)")

    def handle(self, *args, **opts):
        if not settings.DEBUG and not opts["force"]:
            raise CommandError(
                "seed_demo creates a superuser and demo accounts, so it is meant for development. "
                "Run it with DEBUG=True, or pass --force if this environment is disposable."
            )

        password = opts["password"] or get_random_string(24)
        if opts["password"]:
            try:
                validate_password(password)
            except ValidationError as exc:
                raise CommandError("The --password value does not meet the password policy: " + " ".join(exc.messages))

        if opts["reset"]:
            Review.objects.all().delete(); Booking.objects.all().delete()
            PortfolioItem.objects.all().delete(); Service.objects.all().delete()
            ServiceCategory.objects.all().delete(); FAQ.objects.all().delete()

        site = SiteSettings.load()
        site.site_name = "Elegance Decor"
        site.contact_email = site.contact_email or "hello@elegance-decor.example"
        site.contact_phone = site.contact_phone or "+237 600 000 000"
        site.whatsapp = site.whatsapp or "237600000000"
        site.address = site.address or "Yaoundé, Cameroon"
        if not site.hero_image:
            hero = real_image("hero/hero_ballroom.jpg", seed=0)
            site.hero_image = image_content(hero, "hero_ballroom.jpg")
        site.save()

        created_users = []

        def user(username, role, first, last, **extra):
            u, created = User.objects.get_or_create(username=username, defaults={
                "role": role, "first_name": first, "last_name": last, "email": f"{username}@demo.test",
                # demo.test cannot receive mail, so do not strand these accounts
                # behind REQUIRE_EMAIL_VERIFICATION.
                "email_verified": True, **extra})
            if created:
                u.set_password(password)
                if role == "ADMIN":
                    u.is_staff = u.is_superuser = True
                u.save()
                created_users.append(username)
            return u

        user("admin", "ADMIN", "Site", "Admin")
        owner = user("owner", "OWNER", "Amina", "Decor")
        clients = [user(f"client{i}", "CLIENT", n, "Demo", phone=f"+2376000000{i}")
                   for i, n in enumerate(["Grace", "Samuel", "Linda", "Paul"], start=1)]

        cats = {n: ServiceCategory.objects.get_or_create(name=n)[0] for n in ["Weddings", "Birthdays", "Corporate", "Home & Interior"]}
        # Prices reflect real Cameroonian market rates (XAF), anchored on
        # Yaoundé decorator pricing; see docs/superpowers/plans for sources.
        specs = [
            ("Wedding Hall Decoration", "Weddings", 1_250_000, "Full hall styling: ceiling drapes, centrepieces, stage and entrance.", "1 day setup"),
            ("Corporate Event Staging", "Corporate", 600_000, "Branded stage, entrance arch and table dressing for launches and galas.", "1 day setup"),
            ("Birthday Balloon Party", "Birthdays", 200_000, "Balloon arches, themed table and photo corner for kids and adults.", "3 hours setup"),
            ("Children Birthday Party", "Birthdays", 250_000, "Themed kids' setup: character balloons, games corner and treat table.", "3 hours setup"),
            ("Baby Shower Package", "Birthdays", 250_000, "Soft pastel theme, dessert table, welcome sign and balloons.", "3 hours setup"),
            ("Living Room Refresh", "Home & Interior", 100_000, "Cushions, curtains, wall accents and plants to refresh your home.", "1–2 days"),
        ]
        covers = {
            "Wedding Hall Decoration": "services/wedding_hall.jpg",
            "Corporate Event Staging": "services/corporate_event.jpg",
            "Birthday Balloon Party": "services/birthday_party.jpg",
            "Children Birthday Party": "services/children_birthday.jpg",
            "Baby Shower Package": "services/baby_shower.jpg",
            "Living Room Refresh": "services/interior_home.jpg",
        }
        services = []
        for i, (name, cat, price, desc, dur) in enumerate(specs):
            s, created = Service.objects.get_or_create(name=name, defaults={
                "category": cats[cat], "short_description": desc[:90], "description": desc + " Every package is customized to your Colors, theme and budget.",
                "starting_price": price, "duration_note": dur, "is_featured": i < 3})
            if created:
                rel = covers[name]
                s.cover_image = image_content(real_image(rel, seed=i), Path(rel).name)
                s.save()
            services.append(s)

        if not PortfolioItem.objects.exists():
            # (media_type, title, crawled photo under SEED_MEDIA_ROOT)
            gallery = [
                ("IMAGE", "Garden wedding reception", "portfolio/wedding_01.jpg"),
                ("IMAGE", "Gold & white anniversary", "portfolio/wedding_02.jpg"),
                ("SNAPSHOT", "Setting up the stage (behind the scenes)", "portfolio/wedding_03.jpg"),
                ("IMAGE", "Hanging the drapes", "portfolio/wedding_04.jpg"),
                ("IMAGE", "Kids' jungle party", "portfolio/birthday_01.jpg"),
                ("SNAPSHOT", "Pastel baby shower", "portfolio/baby_01.jpg"),
                ("IMAGE", "Corporate gala entrance", "portfolio/corporate_01.jpg"),
                ("IMAGE", "Living room refresh reveal", "portfolio/interior_01.jpg"),
            ]
            for i, (k, t, rel) in enumerate(gallery):
                img = real_image(rel, seed=i + 2)
                name = Path(rel).name
                item = PortfolioItem(title=t, media_type=k, service=services[i % len(services)], created_by=owner,
                                     description="Real setup by our team — book a similar look for your event.")
                item.media_file.save(name, image_content(img, name), save=False)
                item.thumbnail.save(f"thumb_{name}",
                                    image_content(img, f"thumb_{name}", max_size=(600, 450)), save=True)

        if not FAQ.objects.exists():
            FAQ.objects.bulk_create([
                FAQ(question="Do you travel outside the city?", answer="Yes, we travel for events. A small transport fee applies depending on distance — mention the location in your booking request.", keywords="travel, transport, outside, distance"),
                FAQ(question="How long before the event should I book?", answer="We recommend booking at least 2 weeks ahead, and 1–2 months for weddings, so your date is secured.", keywords="advance, notice, early, when"),
                FAQ(question="How do I pay?", answer="Once the owner accepts your booking, a deposit secures the date and the balance is paid on the event day. Mobile money and cash are accepted.", keywords="payment, pay, deposit, momo, mobile money"),
                FAQ(question="Can I choose my own colors and theme?", answer="Absolutely! Describe your colors and theme in the booking details and we will customise the decoration for you.", keywords="colour, color, theme, custom"),
            ])

        if not Booking.objects.exists():
            today = timezone.localdate()
            plan = [("PENDING", 12, 0), ("PENDING", 20, 2), ("ACCEPTED", 9, 1), ("ACCEPTED", 30, 4),
                    ("COMPLETED", -14, 0), ("COMPLETED", -30, 2), ("REJECTED", 5, 3), ("CANCELLED", 15, 5)]
            for n, (status, offset, si) in enumerate(plan):
                c = clients[n % len(clients)]
                b = Booking.objects.create(
                    client=c, service=services[si % len(services)], event_date=today + timedelta(days=offset),
                    event_location=random.Random(n).choice(["Bastos, Yaoundé", "Bonanjo, Douala", "Odza, Yaoundé", "Akwa, Douala"]),
                    event_type=random.Random(n).choice(["Wedding", "Birthday", "Baby shower", "Company party"]),
                    guest_count=40 + n * 15, budget=100000 + n * 40000, contact_phone=c.phone,
                    details="We love soft colors and lots of flowers.", status=status,
                    quoted_price=services[si % len(services)].starting_price if status in ("ACCEPTED", "COMPLETED") else None,
                    owner_response="Happy to do it — we'll call you to confirm details." if status in ("ACCEPTED", "COMPLETED")
                    else ("Sorry, we are fully booked that day." if status == "REJECTED" else ""),
                    responded_at=timezone.now() if status in ("ACCEPTED", "COMPLETED", "REJECTED") else None)
            done = Booking.objects.filter(status="COMPLETED")
            for b, (rating, text) in zip(done, [(5, "Absolutely stunning! Everyone at the party was talking about the decoration."),
                                                (4, "Beautiful work and very professional. Setup finished on time.")]):
                Review.objects.get_or_create(service=b.service, client=b.client, defaults={
                    "booking": b, "rating": rating, "comment": text, "is_verified": True,
                    "owner_reply": "Thank you so much, it was a pleasure!" if rating == 5 else ""})

        self.stdout.write(self.style.SUCCESS("Demo data ready."))
        if created_users:
            self.stdout.write(f"Demo logins: admin / owner / client1 … client4  (password: {password})")
            self.stdout.write("Store that password now — it is not saved anywhere and will not be shown again.")
        else:
            self.stdout.write("Demo accounts already existed; their passwords were left unchanged.")
        self.stdout.write(self.style.WARNING(
            "Demo accounts and content are for development only. Delete them before launch "
            "(seed_demo --reset removes content but never users)."))
