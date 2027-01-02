from django.db import IntegrityError, transaction
from django.db.models import Prefetch, Q
from django.utils import timezone
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsSuperuser

from .models import CatalogContent, ContentRequest
from .notifications import (
    send_admin_wishlist_request_notification,
    send_content_available_notifications,
)
from .providers import (
    CatalogConfigurationError,
    CatalogTimeoutError,
    CatalogUpstreamError,
)
from .serializers import (
    AdminUpsertAvailabilitySerializer,
    AvailabilityQuerySerializer,
    CatalogSearchQuerySerializer,
    ContentRequestSerializer,
    UpdateAvailabilitySerializer,
    WishlistAddSerializer,
)
from .tmdb_service import TMDBClient


def get_catalog_provider() -> TMDBClient:
    """Factory returning the active catalog provider (swappable in the future)."""
    return TMDBClient()


def _annotate_search_results_with_local_state(results: list[dict], user) -> None:
    """Enrich external search results with shared availability & the user's request status."""
    if not results:
        return

    external_ids = [
        item["external_id"] for item in results if isinstance(item.get("external_id"), int)
    ]
    if not external_ids:
        return

    existing_contents = CatalogContent.objects.filter(
        provider="tmdb",
        external_id__in=external_ids,
    )
    content_map = {
        (content.media_type, content.external_id): content
        for content in existing_contents
    }

    content_ids = [c.id for c in existing_contents]
    user_requests = {}
    if content_ids and user and user.is_authenticated:
        for req in ContentRequest.objects.filter(
            user=user,
            content_id__in=content_ids,
            status__in=[ContentRequest.Status.PENDING, ContentRequest.Status.AVAILABLE],
        ):
            user_requests[req.content_id] = req

    for item in results:
        key = (item.get("media_type"), item.get("external_id"))
        content = content_map.get(key)
        if content is None:
            item["availability_status"] = CatalogContent.AvailabilityStatus.UNAVAILABLE
            item["user_request_id"] = None
            item["user_request_status"] = None
        else:
            item["availability_status"] = content.availability_status
            req = user_requests.get(content.id)
            item["user_request_id"] = str(req.id) if req else None
            item["user_request_status"] = req.status if req else None


class CatalogSearchView(APIView):
    """Search movies, TV series, or probable anime via the configured catalog provider."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        serializer = CatalogSearchQuerySerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)

        query = serializer.validated_data["q"]
        search_type = serializer.validated_data["type"]
        page = serializer.validated_data["page"]

        provider = get_catalog_provider()
        try:
            if search_type == "movie":
                data = provider.search_movies(query=query, page=page)
            elif search_type == "tv":
                data = provider.search_tv(query=query, page=page)
            else:
                data = provider.search_anime(query=query, page=page)
        except CatalogConfigurationError as exc:
            return Response(
                {"detail": str(exc)},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except CatalogTimeoutError as exc:
            return Response(
                {"detail": str(exc)},
                status=status.HTTP_504_GATEWAY_TIMEOUT,
            )
        except CatalogUpstreamError as exc:
            return Response(
                {"detail": str(exc)},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        _annotate_search_results_with_local_state(data.get("results", []), request.user)
        return Response(data, status=status.HTTP_200_OK)


class ContentAvailabilityView(APIView):
    """Check shared OTT availability for a specific external catalog title."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        serializer = AvailabilityQuerySerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)

        content = CatalogContent.objects.filter(
            provider=serializer.validated_data["provider"],
            external_id=serializer.validated_data["external_id"],
            media_type=serializer.validated_data["media_type"],
        ).first()

        if content is None:
            return Response(
                {
                    "provider": serializer.validated_data["provider"],
                    "external_id": serializer.validated_data["external_id"],
                    "media_type": serializer.validated_data["media_type"],
                    "availability_status": CatalogContent.AvailabilityStatus.UNAVAILABLE,
                    "availability_updated_at": None,
                },
                status=status.HTTP_200_OK,
            )

        return Response(
            {
                "id": content.id,
                "provider": content.provider,
                "external_id": content.external_id,
                "media_type": content.media_type,
                "availability_status": content.availability_status,
                "availability_updated_at": content.availability_updated_at,
            },
            status=status.HTTP_200_OK,
        )


class WishlistView(APIView):
    """List the authenticated user's wishlist or add an unavailable title to it."""

    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        status_filter = (request.query_params.get("status") or "").strip().upper()
        queryset = ContentRequest.objects.filter(user=request.user).select_related(
            "content"
        )
        if status_filter in ContentRequest.Status.values:
            queryset = queryset.filter(status=status_filter)

        return Response(
            ContentRequestSerializer(queryset, many=True).data,
            status=status.HTTP_200_OK,
        )

    def post(self, request):
        serializer = WishlistAddSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        with transaction.atomic():
            content, created = CatalogContent.objects.get_or_create(
                provider=data["provider"],
                external_id=data["external_id"],
                media_type=data["media_type"],
                defaults={
                    "title": data["title"],
                    "overview": data["overview"],
                    "release_date": data["release_date"],
                    "release_year": data["release_year"],
                    "original_language": data["original_language"],
                    "poster_path": data["poster_path"],
                    "poster_url": data["poster_url"],
                    "backdrop_path": data["backdrop_path"],
                    "rating": data["rating"],
                    "genres": data["genres"],
                },
            )

            if not created and content.availability_status == CatalogContent.AvailabilityStatus.AVAILABLE:
                return Response(
                    {"detail": "This title is already available on Faiz Flix."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if ContentRequest.objects.filter(
                user=request.user,
                content=content,
                status=ContentRequest.Status.PENDING,
            ).exists():
                return Response(
                    {"detail": "You have already requested this title."},
                    status=status.HTTP_409_CONFLICT,
                )

            try:
                content_request = ContentRequest.objects.create(
                    user=request.user,
                    content=content,
                    status=ContentRequest.Status.PENDING,
                )
            except IntegrityError:
                return Response(
                    {"detail": "You have already requested this title."},
                    status=status.HTTP_409_CONFLICT,
                )

        send_admin_wishlist_request_notification(content_request)

        return Response(
            ContentRequestSerializer(content_request).data,
            status=status.HTTP_201_CREATED,
        )


class CancelContentRequestView(APIView):
    """Cancel a PENDING content request owned by the authenticated user."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, pk):
        with transaction.atomic():
            content_request = (
                ContentRequest.objects.select_for_update()
                .select_related("content")
                .filter(id=pk, user=request.user)
                .first()
            )
            if content_request is None:
                return Response(
                    {"detail": "Request not found."},
                    status=status.HTTP_404_NOT_FOUND,
                )
            if content_request.status != ContentRequest.Status.PENDING:
                return Response(
                    {"detail": "Only pending requests can be cancelled."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            content_request.status = ContentRequest.Status.CANCELLED
            content_request.cancelled_at = timezone.now()
            content_request.save(update_fields=["status", "cancelled_at"])

        return Response(
            ContentRequestSerializer(content_request).data,
            status=status.HTTP_200_OK,
        )


class AdminContentRequestsView(APIView):
    """Superuser view listing all requested titles, requester details, and availability."""

    permission_classes = [IsSuperuser]

    def get(self, request):
        query = (request.query_params.get("q") or "").strip()
        media_type = (request.query_params.get("media_type") or "").strip().lower()
        availability = (request.query_params.get("availability") or "").strip().upper()
        req_status = (request.query_params.get("status") or "").strip().upper()

        active_requests_qs = (
            ContentRequest.objects.select_related("user")
            .order_by("-requested_at")
        )
        if req_status in ContentRequest.Status.values:
            active_requests_qs = active_requests_qs.filter(status=req_status)
        else:
            active_requests_qs = active_requests_qs.exclude(
                status=ContentRequest.Status.CANCELLED
            )

        contents = (
            CatalogContent.objects.select_related("availability_updated_by")
            .prefetch_related(
                Prefetch("requests", queryset=active_requests_qs, to_attr="filtered_requests")
            )
            .order_by("-updated_at")
        )

        if query:
            contents = contents.filter(
                Q(title__icontains=query)
                | Q(requests__user__email__icontains=query)
                | Q(requests__user__full_name__icontains=query)
            ).distinct()
        if media_type in CatalogContent.MediaType.values:
            contents = contents.filter(media_type=media_type)
        if availability in CatalogContent.AvailabilityStatus.values:
            contents = contents.filter(availability_status=availability)

        payload = []
        for content in contents:
            filtered = getattr(content, "filtered_requests", [])
            if not filtered and req_status:
                continue
            requesters = [
                {
                    "request_id": str(r.id),
                    "user_id": r.user_id,
                    "full_name": r.user.full_name,
                    "email": r.user.email,
                    "status": r.status,
                    "requested_at": r.requested_at,
                }
                for r in filtered
            ]
            payload.append(
                {
                    "id": content.id,
                    "provider": content.provider,
                    "external_id": content.external_id,
                    "media_type": content.media_type,
                    "title": content.title,
                    "release_year": content.release_year,
                    "poster_url": content.poster_url,
                    "availability_status": content.availability_status,
                    "availability_updated_at": content.availability_updated_at,
                    "availability_updated_by_email": (
                        content.availability_updated_by.email
                        if content.availability_updated_by
                        else None
                    ),
                    "request_count": len(requesters),
                    "requesters": requesters,
                }
            )

        payload.sort(key=lambda item: item["request_count"], reverse=True)
        return Response(payload, status=status.HTTP_200_OK)


class AdminUpdateAvailabilityView(APIView):
    """Superuser endpoint to mark a catalog title as AVAILABLE or UNAVAILABLE."""

    permission_classes = [IsSuperuser]

    def post(self, request, pk):
        serializer = UpdateAvailabilitySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        new_status = serializer.validated_data["availability_status"]
        now = timezone.now()

        recipients_to_notify: list[dict] = []

        with transaction.atomic():
            content = (
                CatalogContent.objects.select_for_update().filter(id=pk).first()
            )
            if content is None:
                return Response(
                    {"detail": "Catalog title not found."},
                    status=status.HTTP_404_NOT_FOUND,
                )

            previous_status = content.availability_status
            content.availability_status = new_status
            content.availability_updated_at = now
            content.availability_updated_by = request.user
            content.save(
                update_fields=[
                    "availability_status",
                    "availability_updated_at",
                    "availability_updated_by",
                    "updated_at",
                ]
            )

            # Synchronize all non-cancelled requests for this title.
            if new_status == CatalogContent.AvailabilityStatus.AVAILABLE:
                pending_qs = content.requests.filter(
                    status=ContentRequest.Status.PENDING
                ).select_related("user")
                if previous_status != CatalogContent.AvailabilityStatus.AVAILABLE:
                    recipients_to_notify = [
                        {"email": req.user.email, "full_name": req.user.full_name}
                        for req in pending_qs
                    ]
                pending_qs.update(status=ContentRequest.Status.AVAILABLE)
            else:
                content.requests.filter(status=ContentRequest.Status.AVAILABLE).update(
                    status=ContentRequest.Status.PENDING
                )

        if recipients_to_notify:
            send_content_available_notifications(
                content=content,
                recipients=recipients_to_notify,
            )

        return Response(
            {
                "id": content.id,
                "title": content.title,
                "availability_status": content.availability_status,
                "availability_updated_at": content.availability_updated_at,
                "detail": f"Updated availability for '{content.title}' to {content.availability_status}.",
            },
            status=status.HTTP_200_OK,
        )


class AdminUpsertContentAvailabilityView(APIView):
    """Superuser endpoint to mark a searched catalog title available/unavailable without any request."""

    permission_classes = [IsSuperuser]

    def post(self, request):
        serializer = AdminUpsertAvailabilitySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        new_status = data["availability_status"]
        now = timezone.now()
        recipients_to_notify: list[dict] = []

        with transaction.atomic():
            content, _created = CatalogContent.objects.select_for_update().get_or_create(
                provider=data["provider"],
                external_id=data["external_id"],
                media_type=data["media_type"],
                defaults={
                    "title": data["title"],
                    "overview": data["overview"],
                    "release_date": data["release_date"],
                    "release_year": data["release_year"],
                    "original_language": data["original_language"],
                    "poster_path": data["poster_path"],
                    "poster_url": data["poster_url"],
                    "backdrop_path": data["backdrop_path"],
                    "rating": data["rating"],
                    "genres": data["genres"],
                    "availability_status": new_status,
                    "availability_updated_at": now,
                    "availability_updated_by": request.user,
                },
            )

            previous_status = content.availability_status
            if not _created:
                content.availability_status = new_status
                content.availability_updated_at = now
                content.availability_updated_by = request.user
                content.save(
                    update_fields=[
                        "availability_status",
                        "availability_updated_at",
                        "availability_updated_by",
                        "updated_at",
                    ]
                )

            if new_status == CatalogContent.AvailabilityStatus.AVAILABLE:
                pending_qs = content.requests.filter(
                    status=ContentRequest.Status.PENDING
                ).select_related("user")
                if _created or previous_status != CatalogContent.AvailabilityStatus.AVAILABLE:
                    recipients_to_notify = [
                        {"email": req.user.email, "full_name": req.user.full_name}
                        for req in pending_qs
                    ]
                pending_qs.update(status=ContentRequest.Status.AVAILABLE)
            else:
                content.requests.filter(status=ContentRequest.Status.AVAILABLE).update(
                    status=ContentRequest.Status.PENDING
                )

        if recipients_to_notify:
            send_content_available_notifications(
                content=content,
                recipients=recipients_to_notify,
            )

        return Response(
            {
                "id": content.id,
                "provider": content.provider,
                "external_id": content.external_id,
                "media_type": content.media_type,
                "title": content.title,
                "availability_status": content.availability_status,
                "availability_updated_at": content.availability_updated_at,
                "detail": f"Marked '{content.title}' as {content.availability_status}.",
            },
            status=status.HTTP_200_OK,
        )
