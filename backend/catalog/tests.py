import io
import json
import smtplib
import socket
import urllib.error
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.db import IntegrityError
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from .models import CatalogContent, ContentRequest

User = get_user_model()


class _FakeHTTPResponse:
    def __init__(self, payload: dict):
        self._bytes = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._bytes

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


@override_settings(
    TMDB_API_KEY="fake-test-key-never-logged",
    TMDB_BASE_URL="https://api.themoviedb.org/3",
    TMDB_IMAGE_BASE_URL="https://image.tmdb.org/t/p/w500",
    TMDB_REQUEST_TIMEOUT=5,
)
class CatalogSearchAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(
            email="viewer@faizflix.example",
            full_name="Faiz Flix Viewer",
            password="StrongPassword!123",
        )
        self.search_url = reverse("catalog:search")

    def test_unauthenticated_request_is_rejected(self):
        response = self.client.get(self.search_url, {"q": "interstellar", "type": "movie"})
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    @patch("catalog.tmdb_service.urllib.request.urlopen")
    def test_successful_movie_search_normalizes_response(self, mock_urlopen):
        mock_urlopen.return_value = _FakeHTTPResponse(
            {
                "page": 1,
                "total_pages": 3,
                "total_results": 42,
                "results": [
                    {
                        "id": 157336,
                        "title": "Interstellar",
                        "overview": "Explorers travel through a wormhole.",
                        "release_date": "2014-11-05",
                        "original_language": "en",
                        "poster_path": "/poster.jpg",
                        "backdrop_path": "/backdrop.jpg",
                        "vote_average": 8.432,
                        "genre_ids": [12, 18, 878],
                        "popularity": 100.0,
                    }
                ],
            }
        )

        self.client.force_authenticate(user=self.user)
        response = self.client.get(
            self.search_url, {"q": "interstellar", "type": "movie", "page": 1}
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertNotIn("fake-test-key-never-logged", str(response.data))
        self.assertEqual(response.data["query"], "interstellar")
        self.assertEqual(response.data["type"], "movie")
        self.assertEqual(response.data["page"], 1)
        self.assertEqual(response.data["total_pages"], 3)
        self.assertEqual(response.data["total_results"], 42)
        self.assertEqual(len(response.data["results"]), 1)

        item = response.data["results"][0]
        self.assertEqual(item["external_id"], 157336)
        self.assertEqual(item["source"], "tmdb")
        self.assertEqual(item["title"], "Interstellar")
        self.assertEqual(item["media_type"], "movie")
        self.assertEqual(item["release_date"], "2014-11-05")
        self.assertEqual(item["release_year"], "2014")
        self.assertEqual(item["original_language"], "en")
        self.assertEqual(item["poster_path"], "/poster.jpg")
        self.assertEqual(item["poster_url"], "https://image.tmdb.org/t/p/w500/poster.jpg")
        self.assertEqual(item["backdrop_path"], "/backdrop.jpg")
        self.assertEqual(item["rating"], 8.4)
        self.assertEqual(item["genres"], ["Adventure", "Drama", "Science Fiction"])
        called_url = mock_urlopen.call_args.args[0].full_url
        self.assertIn("/search/movie?", called_url)
        self.assertNotIn("/search/tv?", called_url)

    @patch("catalog.tmdb_service.urllib.request.urlopen")
    def test_successful_tv_search(self, mock_urlopen):
        mock_urlopen.return_value = _FakeHTTPResponse(
            {
                "page": 2,
                "total_pages": 5,
                "total_results": 88,
                "results": [
                    {
                        "id": 1396,
                        "name": "Breaking Bad",
                        "overview": "A chemistry teacher turns to cooking meth.",
                        "first_air_date": "2008-01-20",
                        "original_language": "en",
                        "poster_path": None,
                        "backdrop_path": None,
                        "vote_average": 8.9,
                        "genre_ids": [18, 80],
                    }
                ],
            }
        )

        self.client.force_authenticate(user=self.user)
        response = self.client.get(
            self.search_url, {"q": "breaking bad", "type": "tv", "page": 2}
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["page"], 2)
        self.assertEqual(response.data["total_pages"], 5)
        item = response.data["results"][0]
        self.assertEqual(item["title"], "Breaking Bad")
        self.assertEqual(item["media_type"], "tv")
        self.assertEqual(item["release_year"], "2008")
        self.assertIsNone(item["poster_url"])
        self.assertEqual(item["genres"], ["Drama", "Crime"])
        called_url = mock_urlopen.call_args.args[0].full_url
        self.assertIn("/search/tv?", called_url)
        self.assertNotIn("/search/movie?", called_url)

    @patch("catalog.tmdb_service.urllib.request.urlopen")
    def test_anime_classification_filters_japanese_animation_only(self, mock_urlopen):
        tv_payload = _FakeHTTPResponse(
            {
                "page": 1,
                "total_pages": 2,
                "total_results": 3,
                "results": [
                    {
                        "id": 37854,
                        "name": "One Piece",
                        "overview": "Pirates search for treasure.",
                        "first_air_date": "1999-10-20",
                        "original_language": "ja",
                        "genre_ids": [16, 10759],
                        "popularity": 200.0,
                    },
                    {
                        "id": 1111,
                        "name": "Western Cartoon",
                        "overview": "Not Japanese.",
                        "first_air_date": "2020-01-01",
                        "original_language": "en",
                        "genre_ids": [16],
                        "popularity": 50.0,
                    },
                    {
                        "id": 2222,
                        "name": "Japanese Live Action Drama",
                        "overview": "Japanese but not animated.",
                        "first_air_date": "2022-01-01",
                        "original_language": "ja",
                        "genre_ids": [18],
                        "popularity": 40.0,
                    },
                ],
            }
        )
        movie_payload = _FakeHTTPResponse(
            {
                "page": 1,
                "total_pages": 1,
                "total_results": 1,
                "results": [
                    {
                        "id": 900667,
                        "title": "One Piece Film Red",
                        "overview": "Animated movie.",
                        "release_date": "2022-08-06",
                        "original_language": "ja",
                        "genre_ids": [16, 12],
                        "popularity": 150.0,
                    }
                ],
            }
        )
        mock_urlopen.side_effect = [tv_payload, movie_payload]

        self.client.force_authenticate(user=self.user)
        response = self.client.get(self.search_url, {"q": "one piece", "type": "anime"})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["type"], "anime")
        self.assertIn("note", response.data)
        titles = [item["title"] for item in response.data["results"]]
        self.assertEqual(titles, ["One Piece", "One Piece Film Red"])
        media_types = {item["media_type"] for item in response.data["results"]}
        self.assertEqual(media_types, {"tv", "movie"})
        self.assertEqual(response.data["total_results"], 2)

        called_urls = [call.args[0].full_url for call in mock_urlopen.call_args_list]
        self.assertTrue(any("/search/tv?" in url for url in called_urls))
        self.assertTrue(any("/search/movie?" in url for url in called_urls))

    @patch("catalog.tmdb_service.urllib.request.urlopen")
    def test_empty_results(self, mock_urlopen):
        mock_urlopen.return_value = _FakeHTTPResponse(
            {"page": 1, "total_pages": 0, "total_results": 0, "results": []}
        )
        self.client.force_authenticate(user=self.user)
        response = self.client.get(
            self.search_url, {"q": "xyznonexistenttitle999", "type": "movie"}
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["results"], [])
        self.assertEqual(response.data["total_results"], 0)

    def test_invalid_search_type_and_query_params(self):
        self.client.force_authenticate(user=self.user)

        bad_type = self.client.get(self.search_url, {"q": "dune", "type": "podcast"})
        self.assertEqual(bad_type.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("type", bad_type.data)

        missing_q = self.client.get(self.search_url, {"type": "movie"})
        self.assertEqual(missing_q.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("q", missing_q.data)

        bad_page = self.client.get(self.search_url, {"q": "dune", "type": "movie", "page": 0})
        self.assertEqual(bad_page.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("page", bad_page.data)

    @override_settings(TMDB_API_KEY="")
    def test_missing_api_key_returns_503(self):
        self.client.force_authenticate(user=self.user)
        response = self.client.get(self.search_url, {"q": "dune", "type": "movie"})
        self.assertEqual(response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)

    @patch("catalog.tmdb_service.urllib.request.urlopen")
    def test_tmdb_http_failure_returns_502_without_leaking_key(self, mock_urlopen):
        mock_urlopen.side_effect = urllib.error.HTTPError(
            url="https://api.themoviedb.org/3/search/movie?api_key=fake-test-key-never-logged",
            code=401,
            msg="Unauthorized",
            hdrs=None,
            fp=io.BytesIO(b'{"status_message":"Invalid API key"}'),
        )
        self.client.force_authenticate(user=self.user)
        response = self.client.get(self.search_url, {"q": "dune", "type": "movie"})

        self.assertEqual(response.status_code, status.HTTP_502_BAD_GATEWAY)
        self.assertNotIn("fake-test-key-never-logged", str(response.data))

    @patch("catalog.tmdb_service.urllib.request.urlopen")
    def test_tmdb_timeout_returns_504(self, mock_urlopen):
        mock_urlopen.side_effect = socket.timeout("timed out")
        self.client.force_authenticate(user=self.user)
        response = self.client.get(self.search_url, {"q": "dune", "type": "movie"})
        self.assertEqual(response.status_code, status.HTTP_504_GATEWAY_TIMEOUT)


class WishlistAndAvailabilityTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user_a = User.objects.create_user(
            email="alice@faizflix.example",
            full_name="Alice Viewer",
            password="StrongPassword!123",
        )
        self.user_b = User.objects.create_user(
            email="bob@faizflix.example",
            full_name="Bob Viewer",
            password="StrongPassword!123",
        )
        self.superuser = User.objects.create_superuser(
            email="admin@faizflix.example",
            full_name="Faiz Admin",
            password="AdminPassword!123",
        )
        self.wishlist_url = reverse("catalog:wishlist")
        self.availability_url = reverse("catalog:availability")
        self.admin_requests_url = reverse("catalog:admin-content-requests")

    def _movie_payload(self, external_id=157336, title="Interstellar"):
        return {
            "provider": "tmdb",
            "external_id": external_id,
            "media_type": "movie",
            "title": title,
            "overview": "Explorers travel through a wormhole.",
            "release_date": "2014-11-05",
            "release_year": "2014",
            "original_language": "en",
            "poster_url": "https://image.tmdb.org/t/p/w500/interstellar.jpg",
            "rating": 8.4,
            "genres": ["Science Fiction", "Drama"],
        }

    def _tv_payload(self, external_id=1396, title="Breaking Bad"):
        return {
            "provider": "tmdb",
            "external_id": external_id,
            "media_type": "tv",
            "title": title,
            "overview": "A chemistry teacher turns to cooking meth.",
            "release_date": "2008-01-20",
            "release_year": "2008",
            "original_language": "en",
            "rating": 8.9,
            "genres": ["Drama", "Crime"],
        }

    def test_add_movie_and_tv_to_wishlist_and_same_external_id_does_not_collide(self):
        self.client.force_authenticate(user=self.user_a)

        movie_res = self.client.post(
            self.wishlist_url,
            self._movie_payload(external_id=100, title="Movie 100"),
            format="json",
        )
        self.assertEqual(movie_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(movie_res.data["content"]["media_type"], "movie")
        self.assertEqual(movie_res.data["status"], ContentRequest.Status.PENDING)

        # Same numeric external_id with media_type="tv" must create a distinct CatalogContent row.
        tv_res = self.client.post(
            self.wishlist_url,
            self._tv_payload(external_id=100, title="TV 100"),
            format="json",
        )
        self.assertEqual(tv_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(tv_res.data["content"]["media_type"], "tv")
        self.assertEqual(CatalogContent.objects.count(), 2)
        self.assertEqual(ContentRequest.objects.count(), 2)

    def test_duplicate_request_prevention_and_shared_catalog_row(self):
        self.client.force_authenticate(user=self.user_a)
        first = self.client.post(self.wishlist_url, self._movie_payload(), format="json")
        self.assertEqual(first.status_code, status.HTTP_201_CREATED)

        dup = self.client.post(self.wishlist_url, self._movie_payload(), format="json")
        self.assertEqual(dup.status_code, status.HTTP_409_CONFLICT)

        # Second user requesting the same movie reuses the single CatalogContent record.
        self.client.force_authenticate(user=self.user_b)
        other_user = self.client.post(self.wishlist_url, self._movie_payload(), format="json")
        self.assertEqual(other_user.status_code, status.HTTP_201_CREATED)
        self.assertEqual(CatalogContent.objects.count(), 1)
        self.assertEqual(ContentRequest.objects.count(), 2)

    def test_user_isolation_and_cancellation(self):
        self.client.force_authenticate(user=self.user_a)
        req_a = self.client.post(self.wishlist_url, self._movie_payload(), format="json")
        req_a_id = req_a.data["id"]

        # Bob cannot see Alice's wishlist item and cannot cancel it.
        self.client.force_authenticate(user=self.user_b)
        bob_list = self.client.get(self.wishlist_url)
        self.assertEqual(bob_list.status_code, status.HTTP_200_OK)
        self.assertEqual(bob_list.data, [])

        cancel_other = self.client.post(
            reverse("catalog:wishlist-cancel", args=[req_a_id]),
            {},
            format="json",
        )
        self.assertEqual(cancel_other.status_code, status.HTTP_404_NOT_FOUND)

        # Alice cancels her own pending request, then can re-request later if she wants.
        self.client.force_authenticate(user=self.user_a)
        cancel_own = self.client.post(
            reverse("catalog:wishlist-cancel", args=[req_a_id]),
            {},
            format="json",
        )
        self.assertEqual(cancel_own.status_code, status.HTTP_200_OK)
        self.assertEqual(cancel_own.data["status"], ContentRequest.Status.CANCELLED)

        # Cancelling again is rejected.
        cancel_twice = self.client.post(
            reverse("catalog:wishlist-cancel", args=[req_a_id]),
            {},
            format="json",
        )
        self.assertEqual(cancel_twice.status_code, status.HTTP_400_BAD_REQUEST)

        # Re-requesting after cancellation is permitted.
        re_request = self.client.post(self.wishlist_url, self._movie_payload(), format="json")
        self.assertEqual(re_request.status_code, status.HTTP_201_CREATED)

    def test_admin_availability_update_syncs_across_all_users(self):
        self.client.force_authenticate(user=self.user_a)
        self.client.post(self.wishlist_url, self._movie_payload(), format="json")
        self.client.force_authenticate(user=self.user_b)
        self.client.post(self.wishlist_url, self._movie_payload(), format="json")

        content = CatalogContent.objects.get()

        # Superuser views aggregated requests with both requesters.
        self.client.force_authenticate(user=self.superuser)
        admin_list = self.client.get(self.admin_requests_url)
        self.assertEqual(admin_list.status_code, status.HTTP_200_OK)
        self.assertEqual(len(admin_list.data), 1)
        self.assertEqual(admin_list.data[0]["request_count"], 2)
        emails = {r["email"] for r in admin_list.data[0]["requesters"]}
        self.assertEqual(emails, {"alice@faizflix.example", "bob@faizflix.example"})

        # Mark as AVAILABLE.
        upd = self.client.post(
            reverse("catalog:admin-update-availability", args=[content.id]),
            {"availability_status": "AVAILABLE"},
            format="json",
        )
        self.assertEqual(upd.status_code, status.HTTP_200_OK)

        # Both Alice and Bob see AVAILABLE immediately.
        for user in (self.user_a, self.user_b):
            self.client.force_authenticate(user=user)
            wl = self.client.get(self.wishlist_url)
            self.assertEqual(wl.data[0]["status"], ContentRequest.Status.AVAILABLE)
            self.assertEqual(
                wl.data[0]["content"]["availability_status"],
                CatalogContent.AvailabilityStatus.AVAILABLE,
            )

        # Shared availability endpoint reflects AVAILABLE.
        avail = self.client.get(
            self.availability_url,
            {"provider": "tmdb", "external_id": 157336, "media_type": "movie"},
        )
        self.assertEqual(avail.status_code, status.HTTP_200_OK)
        self.assertEqual(avail.data["availability_status"], "AVAILABLE")

        # Cannot request an already-available title.
        user_c = User.objects.create_user(
            email="charlie@faizflix.example",
            full_name="Charlie Viewer",
            password="StrongPassword!123",
        )
        self.client.force_authenticate(user=user_c)
        blocked = self.client.post(self.wishlist_url, self._movie_payload(), format="json")
        self.assertEqual(blocked.status_code, status.HTTP_400_BAD_REQUEST)

    def test_unauthorized_access_prevention(self):
        content = CatalogContent.objects.create(
            provider="tmdb",
            external_id=555,
            media_type="movie",
            title="Restricted",
        )

        # Unauthenticated blocked everywhere.
        self.assertEqual(
            self.client.get(self.wishlist_url).status_code, status.HTTP_403_FORBIDDEN
        )
        self.assertEqual(
            self.client.get(self.admin_requests_url).status_code,
            status.HTTP_403_FORBIDDEN,
        )

        # Regular user blocked from admin endpoints.
        self.client.force_authenticate(user=self.user_a)
        self.assertEqual(
            self.client.get(self.admin_requests_url).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.post(
                reverse("catalog:admin-update-availability", args=[content.id]),
                {"availability_status": "AVAILABLE"},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_db_constraint_prevents_duplicate_catalog_content(self):
        CatalogContent.objects.create(
            provider="tmdb",
            external_id=999,
            media_type="movie",
            title="Unique Movie",
        )
        with self.assertRaises(IntegrityError):
            CatalogContent.objects.create(
                provider="tmdb",
                external_id=999,
                media_type="movie",
                title="Duplicate Movie",
            )


@override_settings(
    ADMIN_NOTIFICATION_EMAIL="admin@faizflix.example",
    DEFAULT_FROM_EMAIL="noreply@faizflix.example",
    PORTAL_BASE_URL="http://127.0.0.1:8000",
    MAILERS={
        "default": {
            "BACKEND": "django.core.mail.backends.locmem.EmailBackend",
        }
    },
)
class CatalogEmailNotificationTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user_a = User.objects.create_user(
            email="alice@faizflix.example",
            full_name="Alice Viewer",
            password="StrongPassword!123",
        )
        self.user_b = User.objects.create_user(
            email="bob@faizflix.example",
            full_name="Bob Viewer",
            password="StrongPassword!123",
        )
        self.user_c = User.objects.create_user(
            email="charlie@faizflix.example",
            full_name="Charlie Viewer",
            password="StrongPassword!123",
        )
        self.superuser = User.objects.create_superuser(
            email="admin@faizflix.example",
            full_name="Faiz Admin",
            password="AdminPassword!123",
        )
        self.wishlist_url = reverse("catalog:wishlist")

    def _movie_payload(self):
        return {
            "provider": "tmdb",
            "external_id": 157336,
            "media_type": "movie",
            "title": "Interstellar",
            "release_year": "2014",
        }

    def test_wishlist_add_sends_admin_email_and_duplicate_does_not(self):
        self.client.force_authenticate(user=self.user_a)
        res = self.client.post(self.wishlist_url, self._movie_payload(), format="json")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)

        self.assertEqual(len(mail.outbox), 1)
        admin_email = mail.outbox[0]
        self.assertEqual(admin_email.to, ["admin@faizflix.example"])
        self.assertIn("Interstellar (2014)", admin_email.subject)
        self.assertIn("Alice Viewer", admin_email.body)
        self.assertIn("alice@faizflix.example", admin_email.body)

        # Duplicate request returns 409 and sends no extra email.
        dup = self.client.post(self.wishlist_url, self._movie_payload(), format="json")
        self.assertEqual(dup.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(len(mail.outbox), 1)

    def test_mark_available_notifies_pending_requesters_individually(self):
        self.client.force_authenticate(user=self.user_a)
        self.client.post(self.wishlist_url, self._movie_payload(), format="json")

        self.client.force_authenticate(user=self.user_b)
        self.client.post(self.wishlist_url, self._movie_payload(), format="json")

        # Charlie adds and then cancels — should NOT get the availability email.
        self.client.force_authenticate(user=self.user_c)
        req_c = self.client.post(self.wishlist_url, self._movie_payload(), format="json")
        self.client.post(reverse("catalog:wishlist-cancel", args=[req_c.data["id"]]), {}, format="json")

        mail.outbox.clear()
        content = CatalogContent.objects.get()

        self.client.force_authenticate(user=self.superuser)
        upd = self.client.post(
            reverse("catalog:admin-update-availability", args=[content.id]),
            {"availability_status": "AVAILABLE"},
            format="json",
        )
        self.assertEqual(upd.status_code, status.HTTP_200_OK)

        # Exactly 2 separate emails: Alice and Bob (never Charlie, never grouped).
        self.assertEqual(len(mail.outbox), 2)
        recipients = {tuple(msg.to) for msg in mail.outbox}
        self.assertEqual(
            recipients,
            {("alice@faizflix.example",), ("bob@faizflix.example",)},
        )
        for msg in mail.outbox:
            self.assertIn("Interstellar (2014)", msg.subject)
            self.assertIn("wishlist.html", msg.body)

        # Re-marking AVAILABLE does not send duplicate emails.
        repeat = self.client.post(
            reverse("catalog:admin-update-availability", args=[content.id]),
            {"availability_status": "AVAILABLE"},
            format="json",
        )
        self.assertEqual(repeat.status_code, status.HTTP_200_OK)
        self.assertEqual(len(mail.outbox), 2)

    @patch("catalog.notifications.send_mail", side_effect=smtplib.SMTPException("SMTP down"))
    def test_smtp_failure_does_not_rollback_wishlist_or_availability(self, _mock_send):
        self.client.force_authenticate(user=self.user_a)
        add_res = self.client.post(self.wishlist_url, self._movie_payload(), format="json")
        self.assertEqual(add_res.status_code, status.HTTP_201_CREATED)

        content = CatalogContent.objects.get()
        self.client.force_authenticate(user=self.superuser)
        upd_res = self.client.post(
            reverse("catalog:admin-update-availability", args=[content.id]),
            {"availability_status": "AVAILABLE"},
            format="json",
        )
        self.assertEqual(upd_res.status_code, status.HTTP_200_OK)
        content.refresh_from_db()
        self.assertEqual(
            content.availability_status,
            CatalogContent.AvailabilityStatus.AVAILABLE,
        )

    def test_superuser_can_mark_unrequested_content_available_and_block_requests(self):
        upsert_url = reverse("catalog:admin-upsert-availability")
        payload = {
            **self._movie_payload(),
            "availability_status": "AVAILABLE",
        }

        # Regular user cannot use the upsert availability endpoint.
        self.client.force_authenticate(user=self.user_a)
        forbidden = self.client.post(upsert_url, payload, format="json")
        self.assertEqual(forbidden.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(CatalogContent.objects.count(), 0)

        # Superuser marks Interstellar AVAILABLE with zero ContentRequest rows.
        self.client.force_authenticate(user=self.superuser)
        res = self.client.post(upsert_url, payload, format="json")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["availability_status"], "AVAILABLE")
        self.assertEqual(CatalogContent.objects.count(), 1)
        self.assertEqual(ContentRequest.objects.count(), 0)
        self.assertEqual(len(mail.outbox), 0)

        # Regular user is now blocked from requesting it.
        self.client.force_authenticate(user=self.user_a)
        blocked = self.client.post(self.wishlist_url, self._movie_payload(), format="json")
        self.assertEqual(blocked.status_code, status.HTTP_400_BAD_REQUEST)

        # Superuser toggles it back to UNAVAILABLE.
        self.client.force_authenticate(user=self.superuser)
        toggle_back = self.client.post(
            upsert_url,
            {**self._movie_payload(), "availability_status": "UNAVAILABLE"},
            format="json",
        )
        self.assertEqual(toggle_back.status_code, status.HTTP_200_OK)
        self.assertEqual(toggle_back.data["availability_status"], "UNAVAILABLE")

        # User can now request it normally.
        self.client.force_authenticate(user=self.user_a)
        req_res = self.client.post(self.wishlist_url, self._movie_payload(), format="json")
        self.assertEqual(req_res.status_code, status.HTTP_201_CREATED)
