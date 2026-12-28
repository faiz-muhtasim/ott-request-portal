from django.contrib import admin

from .models import CatalogContent, ContentRequest


@admin.register(CatalogContent)
class CatalogContentAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "media_type",
        "provider",
        "external_id",
        "release_year",
        "availability_status",
        "availability_updated_at",
    )
    list_filter = ("provider", "media_type", "availability_status")
    search_fields = ("title", "external_id")


@admin.register(ContentRequest)
class ContentRequestAdmin(admin.ModelAdmin):
    list_display = ("user", "content", "status", "requested_at", "cancelled_at")
    list_filter = ("status",)
    search_fields = ("user__email", "content__title")
