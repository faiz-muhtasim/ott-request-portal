import uuid

from django.conf import settings
from django.db import models


class CatalogContent(models.Model):
    """Shared catalog record for a movie or TV series across all users.

    Uniqueness is enforced on (provider, external_id, media_type) so numeric IDs
    from different providers or media types (movie vs TV) never collide.
    """

    class MediaType(models.TextChoices):
        MOVIE = "movie", "Movie"
        TV = "tv", "TV Series"

    class AvailabilityStatus(models.TextChoices):
        UNAVAILABLE = "UNAVAILABLE", "Unavailable"
        AVAILABLE = "AVAILABLE", "Available"

    provider = models.CharField(max_length=32, default="tmdb")
    external_id = models.BigIntegerField()
    media_type = models.CharField(max_length=16, choices=MediaType.choices)

    title = models.CharField(max_length=500)
    overview = models.TextField(blank=True, default="")
    release_date = models.CharField(max_length=32, blank=True, default="")
    release_year = models.CharField(max_length=10, blank=True, default="")
    original_language = models.CharField(max_length=16, blank=True, default="")
    poster_path = models.CharField(max_length=255, blank=True, null=True)
    poster_url = models.URLField(max_length=500, blank=True, null=True)
    backdrop_path = models.CharField(max_length=255, blank=True, null=True)
    rating = models.FloatField(null=True, blank=True)
    genres = models.JSONField(default=list, blank=True)

    availability_status = models.CharField(
        max_length=20,
        choices=AvailabilityStatus.choices,
        default=AvailabilityStatus.UNAVAILABLE,
    )
    availability_updated_at = models.DateTimeField(null=True, blank=True)
    availability_updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="availability_updates",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["provider", "external_id", "media_type"],
                name="unique_catalog_content_identity",
            ),
        ]
        indexes = [
            models.Index(
                fields=["provider", "media_type", "external_id"],
                name="catalog_lookup_idx",
            ),
            models.Index(
                fields=["availability_status"],
                name="catalog_availability_idx",
            ),
        ]

    def __str__(self):
        return f"{self.title} ({self.provider}:{self.media_type}:{self.external_id})"


class ContentRequest(models.Model):
    """Associates a regular user with a shared CatalogContent record."""

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        AVAILABLE = "AVAILABLE", "Available"
        CANCELLED = "CANCELLED", "Cancelled"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="content_requests",
    )
    content = models.ForeignKey(
        CatalogContent,
        on_delete=models.CASCADE,
        related_name="requests",
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
    )
    requested_at = models.DateTimeField(auto_now_add=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-requested_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "content"],
                condition=models.Q(status="PENDING"),
                name="unique_active_user_content_request",
            ),
        ]
        indexes = [
            models.Index(
                fields=["user", "status"],
                name="request_user_status_idx",
            ),
        ]

    def __str__(self):
        return f"{self.user.email} -> {self.content.title} ({self.status})"
