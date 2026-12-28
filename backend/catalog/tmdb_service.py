"""Reusable TMDB v3 client that normalizes movie, TV, and heuristic anime search results.

Anime classification limitation:
TMDB does not have a dedicated "anime" media type. For `type=anime`, this client
queries both TMDB's TV and movie search endpoints and keeps entries where:
  - original_language == "ja" (Japanese), AND
  - Animation genre ID (16) is present in genre_ids.

Limitations to keep in mind:
  - Not every Japanese animated title is universally considered anime, and some
    anime-styled co-productions have a non-Japanese original_language.
  - Because TMDB paginates `/search/tv` and `/search/movie` separately before we
    filter, each returned page may contain fewer items than a standard TMDB page,
    and `total_results` reflects the filtered items for the requested page.
  - The CatalogProvider protocol lets us plug in a dedicated anime catalog API
    (such as AniList or Jikan) later without changing views or frontend code.
"""

import json
import logging
import socket
import urllib.error
import urllib.parse
import urllib.request

from django.conf import settings

from .providers import (
    CatalogConfigurationError,
    CatalogTimeoutError,
    CatalogUpstreamError,
)

logger = logging.getLogger(__name__)

ANIMATION_GENRE_ID = 16

# Standard TMDB genre IDs (avoids extra network round-trips on every search).
MOVIE_GENRES = {
    28: "Action",
    12: "Adventure",
    16: "Animation",
    35: "Comedy",
    80: "Crime",
    99: "Documentary",
    18: "Drama",
    10751: "Family",
    14: "Fantasy",
    36: "History",
    27: "Horror",
    10402: "Music",
    9648: "Mystery",
    10749: "Romance",
    878: "Science Fiction",
    10770: "TV Movie",
    53: "Thriller",
    10752: "War",
    37: "Western",
}

TV_GENRES = {
    10759: "Action & Adventure",
    16: "Animation",
    35: "Comedy",
    80: "Crime",
    99: "Documentary",
    18: "Drama",
    10751: "Family",
    10762: "Kids",
    9648: "Mystery",
    10763: "News",
    10764: "Reality",
    10765: "Sci-Fi & Fantasy",
    10766: "Soap",
    10767: "Talk",
    10768: "War & Politics",
    37: "Western",
}


class TMDBClient:
    """HTTP client for The Movie Database (TMDB) v3 API."""

    source = "tmdb"

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        image_base_url: str | None = None,
        timeout: int | None = None,
    ):
        self.api_key = (
            api_key if api_key is not None else getattr(settings, "TMDB_API_KEY", "")
        ).strip()
        self.base_url = (
            base_url
            if base_url is not None
            else getattr(settings, "TMDB_BASE_URL", "https://api.themoviedb.org/3")
        ).rstrip("/")
        self.image_base_url = (
            image_base_url
            if image_base_url is not None
            else getattr(
                settings, "TMDB_IMAGE_BASE_URL", "https://image.tmdb.org/t/p/w500"
            )
        ).rstrip("/")
        self.timeout = (
            timeout
            if timeout is not None
            else getattr(settings, "TMDB_REQUEST_TIMEOUT", 10)
        )

    def _get_json(self, path: str, params: dict) -> dict:
        if not self.api_key:
            raise CatalogConfigurationError(
                "TMDB API key is not configured on the server."
            )

        query_string = urllib.parse.urlencode(
            {
                **params,
                "api_key": self.api_key,
                "include_adult": "false",
            }
        )
        url = f"{self.base_url}{path}?{query_string}"
        request = urllib.request.Request(
            url,
            headers={"Accept": "application/json"},
            method="GET",
        )

        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw_body = response.read().decode("utf-8")
        except (TimeoutError, socket.timeout) as exc:
            logger.warning("TMDB request timed out for path %s", path)
            raise CatalogTimeoutError(
                "The catalog service took too long to respond. Please try again."
            ) from exc
        except urllib.error.HTTPError as exc:
            # Log only path and status code; never log URL/query string containing api_key.
            logger.warning("TMDB returned HTTP %s for path %s", exc.code, path)
            raise CatalogUpstreamError(
                "The catalog service returned an error. Please try again later."
            ) from exc
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, (TimeoutError, socket.timeout)):
                logger.warning("TMDB request timed out for path %s", path)
                raise CatalogTimeoutError(
                    "The catalog service took too long to respond. Please try again."
                ) from exc
            logger.warning("TMDB network error for path %s: %s", path, type(exc.reason).__name__)
            raise CatalogUpstreamError(
                "Unable to reach the catalog service right now."
            ) from exc

        try:
            data = json.loads(raw_body)
        except json.JSONDecodeError as exc:
            logger.warning("TMDB returned invalid JSON for path %s", path)
            raise CatalogUpstreamError(
                "The catalog service returned an unexpected response."
            ) from exc

        if not isinstance(data, dict):
            raise CatalogUpstreamError(
                "The catalog service returned an unexpected response format."
            )
        return data

    def _normalize_item(self, raw: dict, media_type: str) -> dict:
        genre_map = MOVIE_GENRES if media_type == "movie" else TV_GENRES
        genre_ids = [
            gid for gid in (raw.get("genre_ids") or []) if isinstance(gid, int)
        ]
        genres = [genre_map[gid] for gid in genre_ids if gid in genre_map]

        release_date = (
            raw.get("release_date")
            if media_type == "movie"
            else raw.get("first_air_date")
        ) or ""
        release_year = release_date[:4] if len(release_date) >= 4 else ""

        poster_path = raw.get("poster_path") or None
        backdrop_path = raw.get("backdrop_path") or None
        vote_average = raw.get("vote_average")
        rating = round(float(vote_average), 1) if isinstance(vote_average, (int, float)) else None

        title = (
            raw.get("title") or raw.get("original_title") or ""
            if media_type == "movie"
            else raw.get("name") or raw.get("original_name") or ""
        )

        return {
            "external_id": raw.get("id"),
            "source": self.source,
            "title": title,
            "overview": (raw.get("overview") or "").strip(),
            "media_type": media_type,
            "release_date": release_date,
            "release_year": release_year,
            "original_language": raw.get("original_language") or "",
            "poster_path": poster_path,
            "poster_url": (
                f"{self.image_base_url}{poster_path}" if poster_path else None
            ),
            "backdrop_path": backdrop_path,
            "rating": rating,
            "genre_ids": genre_ids,
            "genres": genres,
            "_popularity": raw.get("popularity") or 0.0,
        }

    def _strip_internal_fields(self, item: dict) -> dict:
        return {k: v for k, v in item.items() if not k.startswith("_")}

    def _is_probable_anime(self, raw: dict) -> bool:
        original_language = (raw.get("original_language") or "").lower()
        genre_ids = raw.get("genre_ids") or []
        return original_language == "ja" and ANIMATION_GENRE_ID in genre_ids

    def search_movies(self, query: str, page: int = 1) -> dict:
        payload = self._get_json("/search/movie", {"query": query, "page": page})
        raw_results = payload.get("results") or []
        results = [
            self._strip_internal_fields(self._normalize_item(item, "movie"))
            for item in raw_results
            if isinstance(item, dict)
        ]
        return {
            "query": query,
            "type": "movie",
            "page": int(payload.get("page") or page),
            "total_pages": int(payload.get("total_pages") or 0),
            "total_results": int(payload.get("total_results") or 0),
            "results": results,
        }

    def search_tv(self, query: str, page: int = 1) -> dict:
        payload = self._get_json("/search/tv", {"query": query, "page": page})
        raw_results = payload.get("results") or []
        results = [
            self._strip_internal_fields(self._normalize_item(item, "tv"))
            for item in raw_results
            if isinstance(item, dict)
        ]
        return {
            "query": query,
            "type": "tv",
            "page": int(payload.get("page") or page),
            "total_pages": int(payload.get("total_pages") or 0),
            "total_results": int(payload.get("total_results") or 0),
            "results": results,
        }

    def search_anime(self, query: str, page: int = 1) -> dict:
        tv_payload = self._get_json("/search/tv", {"query": query, "page": page})
        movie_payload = self._get_json("/search/movie", {"query": query, "page": page})

        seen: set[tuple[str, int | None]] = set()
        candidates: list[dict] = []

        for media_type, payload in (("tv", tv_payload), ("movie", movie_payload)):
            for raw in payload.get("results") or []:
                if not isinstance(raw, dict) or not self._is_probable_anime(raw):
                    continue
                key = (media_type, raw.get("id"))
                if key in seen:
                    continue
                seen.add(key)
                candidates.append(self._normalize_item(raw, media_type))

        candidates.sort(key=lambda item: item.get("_popularity", 0.0), reverse=True)
        results = [self._strip_internal_fields(item) for item in candidates]

        max_total_pages = max(
            int(tv_payload.get("total_pages") or 0),
            int(movie_payload.get("total_pages") or 0),
        )

        return {
            "query": query,
            "type": "anime",
            "page": page,
            "total_pages": max_total_pages,
            "total_results": len(results),
            "note": (
                "Anime results are filtered heuristically from TMDB (Japanese original "
                "language + Animation genre) and may be incomplete."
            ),
            "results": results,
        }
