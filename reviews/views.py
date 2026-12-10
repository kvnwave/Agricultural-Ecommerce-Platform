from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from chat.models import Offer
from config.throttling import allow as allow_request
from notifications.services import notify_review_received

from .forms import ReviewForm
from .models import Review


def _reviewer_role(offer, user):
    """This deal's heading for ``user``, or the offer's 404 if they are outside it.

    `Review.role_for` raises rather than guess a role. The view turns that into
    the same 404 a stranger gets, so an impossible state cannot become a 500 and
    cannot file a review under a role nobody held.
    """

    try:
        return Review.role_for(offer, user)
    except ValueError as error:
        raise Http404("Offer not found.") from error


@login_required
@require_http_methods(["GET", "POST"])
def review_create(request, offer_public_id):
    """Rate the other party of an accepted offer.

    The offer is the proof of the deal: without one there is nothing to rate,
    so an ineligible request lands back in the thread with a message rather
    than rendering a form that could not be saved.
    """

    offer = get_object_or_404(
        Offer.objects.select_related(
            "conversation__buyer",
            "conversation__farmer",
        ),
        public_id=offer_public_id,
    )
    conversation = offer.conversation
    if not conversation.is_participant(request.user):
        # Same 404 as a missing offer so ids cannot be enumerated.
        raise Http404("Offer not found.")

    thread_url = reverse("chat_thread", args=[conversation.public_id])
    if offer.status != Offer.Status.ACCEPTED:
        messages.error(request, "A review opens once an offer is accepted.")
        return redirect(thread_url)
    if Review.objects.filter(offer=offer, reviewer=request.user).exists():
        messages.info(request, "You already reviewed this deal.")
        return redirect(thread_url)

    reviewee = conversation.other_party(request.user)
    reviewer_role = _reviewer_role(offer, request.user)
    if request.method == "POST":
        limit, window = settings.REVIEW_RATE
        if not allow_request(
            "review",
            request.user.pk,
            limit=limit,
            window=window,
        ):
            response = HttpResponse("Too many reviews. Try again later.", status=429)
            response["Retry-After"] = str(window)
            return response

        form = ReviewForm(request.POST)
        if form.is_valid():
            review = form.save(commit=False)
            review.offer = offer
            review.reviewer = request.user
            review.reviewee = reviewee
            review.role = reviewer_role
            try:
                # A double submit can win the race with the unique constraint;
                # the save is its own transaction so that failure is contained.
                with transaction.atomic():
                    review.save()
                    # The rated side hears about it once the row is committed,
                    # through the same bell and email outbox as every other
                    # event.
                    transaction.on_commit(
                        lambda review_pk=review.pk: notify_review_received(
                            review_pk
                        )
                    )
            except IntegrityError:
                # A double submit lost the race with the unique constraint.
                messages.info(request, "You already reviewed this deal.")
                return redirect(thread_url)
            messages.success(request, "Your review was posted.")
            return redirect(thread_url)
    else:
        form = ReviewForm()

    return render(
        request,
        "reviews/review_form.html",
        {
            "form": form,
            "offer": offer,
            "conversation": conversation,
            "reviewee": reviewee,
            "reviewee_role": reviewer_role,
        },
    )
