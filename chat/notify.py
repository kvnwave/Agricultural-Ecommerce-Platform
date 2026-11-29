def notify_new_message(message_id):
    """Create the recipient's notification and queue any email.

    Called through ``transaction.on_commit`` from the WebSocket consumer. The
    import stays inside the function so chat never loads notification models
    while Django is still building the app registry.
    """

    from notifications.services import notify_new_message as create_notification

    return create_notification(message_id)
