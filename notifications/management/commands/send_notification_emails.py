from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db.models import Q
from django.utils import timezone

from notifications.models import NotificationDelivery
from notifications.services import mark_failed, mark_sent, send_email

# A claimed row is hidden from other scheduler runs for this long. If the
# process dies mid-send, the row becomes due again instead of getting stuck.
CLAIM_LEASE = timedelta(minutes=5)


class Command(BaseCommand):
    help = "Send queued notification emails and record delivery status."

    def add_arguments(self, parser):
        parser.add_argument(
            "--limit",
            type=int,
            default=100,
            help="Maximum number of queued emails to process (default: 100).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report what would be sent without sending or changing rows.",
        )

    def handle(self, *args, **options):
        limit = max(options["limit"], 1)
        dry_run = options["dry_run"]
        now = timezone.now()

        due = (
            NotificationDelivery.objects.filter(
                channel=NotificationDelivery.Channel.EMAIL,
                status=NotificationDelivery.Status.PENDING,
            )
            .filter(Q(next_attempt_at__isnull=True) | Q(next_attempt_at__lte=now))
            .select_related("notification__recipient")
            .order_by("created_at", "id")[:limit]
        )

        sent = failed = 0
        for delivery in due:
            if dry_run:
                self.stdout.write(
                    f"[dry-run] would send to {delivery.notification.recipient.email}: "
                    f"{delivery.notification.title}"
                )
                continue

            # Conditional update claims the row atomically, so two overlapping
            # scheduler runs cannot both send the same message.
            claimed = NotificationDelivery.objects.filter(
                pk=delivery.pk,
                status=NotificationDelivery.Status.PENDING,
            ).update(next_attempt_at=now + CLAIM_LEASE)
            if not claimed:
                continue
            delivery.refresh_from_db()

            try:
                send_email(delivery)
            except Exception as error:  # noqa: BLE001 - one bad row must not stop the batch
                mark_failed(delivery, error)
                failed += 1
                self.stderr.write(
                    f"Delivery {delivery.pk} failed: {error}"
                )
            else:
                mark_sent(delivery)
                sent += 1

        if dry_run:
            self.stdout.write(f"Checked {len(due)} queued email(s); nothing was sent.")
            return

        self.stdout.write(
            f"Sent {sent} notification email(s); {failed} failed."
        )
