import logging

from django.conf import settings
from django.core.mail import send_mail

from .models import CatalogContent, ContentRequest

logger = logging.getLogger(__name__)


def _media_label(content: CatalogContent) -> str:
    return "TV Series" if content.media_type == CatalogContent.MediaType.TV else "Movie"


def _title_with_year(content: CatalogContent) -> str:
    return f"{content.title} ({content.release_year})" if content.release_year else content.title


def send_admin_wishlist_request_notification(content_request: ContentRequest) -> bool:
    """Notify the administrator when a member adds a title to their wishlist."""
    admin_email = getattr(settings, "ADMIN_NOTIFICATION_EMAIL", "").strip()
    if not admin_email:
        logger.warning(
            "ADMIN_NOTIFICATION_EMAIL is not configured; skipping content request notification."
        )
        return False

    content = content_request.content
    user = content_request.user
    title_display = _title_with_year(content)
    requested_at = (
        content_request.requested_at.isoformat()
        if content_request.requested_at
        else "unknown"
    )

    subject = f"New Faiz Flix request: {title_display}"
    message = (
        "A member has added a title to their Faiz Flix wishlist.\n\n"
        f"Title: {title_display}\n"
        f"Type: {_media_label(content)}\n"
        f"Requested by: {user.full_name} ({user.email})\n"
        f"Requested at (UTC): {requested_at}\n"
    )
    try:
        send_mail(
            subject=subject,
            message=message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[admin_email],
            fail_silently=False,
        )
        return True
    except Exception:
        logger.exception(
            "Failed to send admin notification for content request %s",
            content_request.id,
        )
        return False


def send_content_available_notifications(
    *,
    content: CatalogContent,
    recipients: list[dict],
) -> int:
    """Send individual emails to users whose pending requests became available.

    Each item in `recipients` should be {"email": str, "full_name": str}.
    Sending separate messages prevents leaking members' email addresses to each other.
    """
    if not recipients:
        return 0

    base_url = getattr(settings, "PORTAL_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
    wishlist_url = f"{base_url}/wishlist.html"
    title_display = _title_with_year(content)
    media_label = _media_label(content)
    subject = f"Now available on Faiz Flix: {title_display}"

    sent_count = 0
    for recipient in recipients:
        email = recipient["email"]
        full_name = recipient["full_name"]
        message = (
            f"Hello {full_name},\n\n"
            f"Good news! Your requested {media_label.lower()} \"{title_display}\" "
            "has been added to Faiz Flix and is now available.\n\n"
            f"Check your wishlist here: {wishlist_url}\n"
        )
        try:
            send_mail(
                subject=subject,
                message=message,
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[email],
                fail_silently=False,
            )
            sent_count += 1
        except Exception:
            logger.exception(
                "Failed to send availability notification for content %s to %s",
                content.id,
                email,
            )
    return sent_count
