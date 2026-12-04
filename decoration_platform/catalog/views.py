from django.db.models import Avg, Count, Q
from django.shortcuts import get_object_or_404, render

from .models import PortfolioItem, Service, ServiceCategory


def service_list(request):
    services = Service.objects.filter(is_active=True).select_related("category").annotate(
        avg_rating=Avg("reviews__rating", filter=Q(reviews__is_visible=True)),
        review_count=Count("reviews", filter=Q(reviews__is_visible=True)),
    ).order_by("-is_featured", "name")
    category = request.GET.get("category")
    if category:
        services = services.filter(category_id=category)
    q = request.GET.get("q", "").strip()
    if q:
        services = services.filter(Q(name__icontains=q) | Q(description__icontains=q))
    from core.pagination import paginate
    page, querystring_prefix = paginate(request, services, per_page=24)
    return render(request, "catalog/service_list.html", {
        "services": page,
        "categories": ServiceCategory.objects.all(),
        "current_category": category,
        "q": q,
        "querystring_prefix": querystring_prefix,
    })


def service_detail(request, pk):
    service = get_object_or_404(Service, pk=pk, is_active=True)
    reviews = service.reviews.filter(is_visible=True).select_related("client")
    media = service.portfolio_items.filter(is_published=True)[:8]
    can_review = False
    has_reviewed = False
    if request.user.is_authenticated and request.user.effective_role == "CLIENT":
        has_reviewed = reviews.filter(client=request.user).exists() or service.reviews.filter(client=request.user).exists()
        can_review = not has_reviewed
    from core.pagination import paginate
    review_page, review_qs = paginate(request, reviews, per_page=12, param="reviews_page")
    return render(request, "catalog/service_detail.html", {
        "service": service, "reviews": review_page, "media": media, "stats": service.review_stats,
        "can_review": can_review, "has_reviewed": has_reviewed,
        "querystring_prefix": review_qs, "param": "reviews_page",
    })


def gallery(request):
    items = PortfolioItem.objects.filter(is_published=True).select_related("service")
    kind = request.GET.get("type")
    if kind in PortfolioItem.MediaType.values:
        items = items.filter(media_type=kind)
    from core.pagination import paginate
    page, querystring_prefix = paginate(request, items, per_page=24)
    return render(request, "catalog/gallery.html", {
        "items": page, "kind": kind, "types": PortfolioItem.MediaType.choices,
        "querystring_prefix": querystring_prefix,
    })
