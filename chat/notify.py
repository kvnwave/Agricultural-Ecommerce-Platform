def notify_new_message(message_id):
    """Create the recipient's notification and queue any email.

    Called through ``transaction.on_commit`` from the WebSocket consumer. The
    import stays inside the function so chat never loads notification models
    while Django is still building the app registry.
    """

    from notifications.services import notify_new_message as create_notification

    return create_notification(message_id)


def notify_new_offer(offer_id):
    """Create the seller's notification for a buyer's price proposal."""

    from notifications.services import notify_new_offer as create_offer_notification

    return create_offer_notification(offer_id)


def notify_offer_decision(offer_id):
    """Tell the buyer the seller accepted or declined, for the activity log."""

    from notifications.services import (
        notify_offer_decision as create_decision_notification,
    )

    return create_decision_notification(offer_id)
