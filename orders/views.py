"""The farmer's view of the deals their listings produced."""

from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count
from django.shortcuts import redirect, render
from django.urls import reverse

from listings.views import farmer_required

from .models import Order

PAGE_SIZE = 24


def purchases_context(user, page_number=None):
    """One account's purchase history, ready for a template panel.

    The status is derived, so the panel reads the review count once per row
    through ``reviews_count`` and totals in memory.
    """

    orders = list(
        Order.objects.filter(buyer=user)
        .select_related("farmer__profile", "listing")
        .annotate(
            reviews_count=Count("offer__reviews__reviewer", distinct=True)
        )
    )

    spent = sum(
        (order.total for order in orders if order.status != Order.Status.AGREED),
        Decimal("0.00"),
    )
    counts = {
        Order.Status.COMPLETED: 0,
        Order.Status.SEMI_COMPLETED: 0,
        Order.Status.AGREED: 0,
    }
    for order in orders:
        counts[order.status] += 1

    page_obj = Paginator(orders, PAGE_SIZE).get_page(page_number)
    return {
        "order_page_obj": page_obj,
        "orders": page_obj.object_list,
        "order_count": len(orders),
        # A farmer who used to buy keeps the history: the profile shows the
        # Orders tab when there is a purchase to show, whatever the role is.
        "has_purchase_history": bool(orders),
        "spent": spent,
        "completed_count": counts[Order.Status.COMPLETED],
        "semi_completed_count": counts[Order.Status.SEMI_COMPLETED],
        "agreed_count": counts[Order.Status.AGREED],
    }


@login_required
def buyer_orders(request):
    """The purchase history lives in the profile now; keep the old URL alive."""

    return redirect(f"{reverse('profile')}?tab=orders")


@farmer_required
def sales(request):
    """Completed, semi-completed and running deals, newest first.

    The status is derived, so the page reads the review count once per row
    through ``reviews_count`` and totals in memory. That keeps one query for
    the whole page; revisit it if a seller ever has thousands of deals.
    """

    orders = list(
        Order.objects.filter(farmer=request.user)
        .select_related("buyer__profile", "listing")
        .annotate(
            reviews_count=Count("offer__reviews__reviewer", distinct=True)
        )
    )

    income = sum(
        (order.total for order in orders if order.status != Order.Status.AGREED),
        Decimal("0.00"),
    )
    counts = {
        Order.Status.COMPLETED: 0,
        Order.Status.SEMI_COMPLETED: 0,
        Order.Status.AGREED: 0,
    }
    for order in orders:
        counts[order.status] += 1

    page_obj = Paginator(orders, PAGE_SIZE).get_page(request.GET.get("page"))
    return render(
        request,
        "orders/sales.html",
        {
            "page_obj": page_obj,
            "orders": page_obj.object_list,
            "income": income,
            "completed_count": counts[Order.Status.COMPLETED],
            "semi_completed_count": counts[Order.Status.SEMI_COMPLETED],
            "agreed_count": counts[Order.Status.AGREED],
        },
    )
