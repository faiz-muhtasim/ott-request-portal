from rest_framework import serializers

from .models import CatalogContent, ContentRequest

SUPPORTED_SEARCH_TYPES = ("movie", "tv", "anime")


class CatalogSearchQuerySerializer(serializers.Serializer):
    q = serializers.CharField(
        min_length=1,
        max_length=100,
        trim_whitespace=True,
        error_messages={
            "required": "Please enter a search query.",
            "blank": "Please enter a search query.",
            "max_length": "Search query must be 100 characters or fewer.",
        },
    )
    type = serializers.ChoiceField(
        choices=SUPPORTED_SEARCH_TYPES,
        default="movie",
        error_messages={
            "invalid_choice": "Unsupported search type. Choose movie, tv, or anime.",
        },
    )
    page = serializers.IntegerField(
        min_value=1,
        max_value=500,
        default=1,
        error_messages={
            "invalid": "Page must be a valid integer.",
            "min_value": "Page must be at least 1.",
            "max_value": "Page must be 500 or less.",
        },
    )


class AvailabilityQuerySerializer(serializers.Serializer):
    provider = serializers.CharField(max_length=32, default="tmdb")
    external_id = serializers.IntegerField(min_value=1)
    media_type = serializers.ChoiceField(choices=CatalogContent.MediaType.choices)

    def validate_provider(self, value: str) -> str:
        return value.strip().lower()


class WishlistAddSerializer(serializers.Serializer):
    provider = serializers.CharField(max_length=32, default="tmdb")
    external_id = serializers.IntegerField(min_value=1)
    media_type = serializers.ChoiceField(choices=CatalogContent.MediaType.choices)
    title = serializers.CharField(max_length=500, trim_whitespace=True)
    overview = serializers.CharField(required=False, allow_blank=True, default="")
    release_date = serializers.CharField(
        max_length=32, required=False, allow_blank=True, default=""
    )
    release_year = serializers.CharField(
        max_length=10, required=False, allow_blank=True, default=""
    )
    original_language = serializers.CharField(
        max_length=16, required=False, allow_blank=True, default=""
    )
    poster_path = serializers.CharField(
        max_length=255, required=False, allow_blank=True, allow_null=True, default=None
    )
    poster_url = serializers.URLField(
        max_length=500, required=False, allow_blank=True, allow_null=True, default=None
    )
    backdrop_path = serializers.CharField(
        max_length=255, required=False, allow_blank=True, allow_null=True, default=None
    )
    rating = serializers.FloatField(required=False, allow_null=True, default=None)
    genres = serializers.ListField(
        child=serializers.CharField(max_length=64),
        required=False,
        default=list,
    )

    def validate_provider(self, value: str) -> str:
        return value.strip().lower()


class CatalogContentSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = CatalogContent
        fields = (
            "id",
            "provider",
            "external_id",
            "media_type",
            "title",
            "overview",
            "release_date",
            "release_year",
            "poster_url",
            "rating",
            "genres",
            "availability_status",
            "availability_updated_at",
        )
        read_only_fields = fields


class ContentRequestSerializer(serializers.ModelSerializer):
    content = CatalogContentSummarySerializer(read_only=True)

    class Meta:
        model = ContentRequest
        fields = (
            "id",
            "status",
            "requested_at",
            "cancelled_at",
            "content",
        )
        read_only_fields = fields


class UpdateAvailabilitySerializer(serializers.Serializer):
    availability_status = serializers.ChoiceField(
        choices=CatalogContent.AvailabilityStatus.choices,
    )


class AdminUpsertAvailabilitySerializer(WishlistAddSerializer):
    """Allows superusers to create/update availability for any catalog title without a request."""

    availability_status = serializers.ChoiceField(
        choices=CatalogContent.AvailabilityStatus.choices,
        default=CatalogContent.AvailabilityStatus.AVAILABLE,
    )
