"""Reusable, accessible pagination helpers (scale to many clients/rows)."""

from __future__ import annotations

from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator

DEFAULT_PAGE_SIZE = 24


def paginate(request, queryset, per_page: int = DEFAULT_PAGE_SIZE, param: str = "page"):
    """Return (page_obj, querystring_prefix) for a request + queryset.

    `querystring_prefix` preserves current filters/search (minus `page`) so
    pagination links keep the active query, e.g. `?q=foo&page=2`.
    """
    paginator = Paginator(queryset, per_page)
    page_number = request.GET.get(param, 1)
    try:
        page = paginator.page(page_number)
    except PageNotAnInteger:
        page = paginator.page(1)
    except EmptyPage:
        page = paginator.page(paginator.num_pages or 1)

    kept = request.GET.copy()
    kept.pop(param, None)
    encoded = kept.urlencode()
    querystring_prefix = (encoded + "&") if encoded else ""
    return page, querystring_prefix
