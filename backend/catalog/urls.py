from django.urls import path

from .views import (
    AdminContentRequestsView,
    AdminUpdateAvailabilityView,
    AdminUpsertContentAvailabilityView,
    CancelContentRequestView,
    CatalogSearchView,
    ContentAvailabilityView,
    WishlistView,
)

app_name = "catalog"

urlpatterns = [
    path("search/", CatalogSearchView.as_view(), name="search"),
    path("availability/", ContentAvailabilityView.as_view(), name="availability"),
    path("wishlist/", WishlistView.as_view(), name="wishlist"),
    path(
        "wishlist/<uuid:pk>/cancel/",
        CancelContentRequestView.as_view(),
        name="wishlist-cancel",
    ),
    path(
        "admin/requests/",
        AdminContentRequestsView.as_view(),
        name="admin-content-requests",
    ),
    path(
        "admin/content/availability/",
        AdminUpsertContentAvailabilityView.as_view(),
        name="admin-upsert-availability",
    ),
    path(
        "admin/content/<int:pk>/availability/",
        AdminUpdateAvailabilityView.as_view(),
        name="admin-update-availability",
    ),
]
