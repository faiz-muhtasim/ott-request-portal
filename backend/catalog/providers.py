"""Provider abstraction so external catalog sources (TMDB, future anime APIs) stay replaceable."""

from typing import Protocol


class CatalogConfigurationError(Exception):
    """Raised when required external catalog credentials are missing."""


class CatalogTimeoutError(Exception):
    """Raised when an external catalog request times out."""


class CatalogUpstreamError(Exception):
    """Raised when an external catalog provider fails or returns invalid data."""


class CatalogProvider(Protocol):
    """Interface implemented by external movie/TV/anime catalog providers."""

    def search_movies(self, query: str, page: int = 1) -> dict: ...

    def search_tv(self, query: str, page: int = 1) -> dict: ...

    def search_anime(self, query: str, page: int = 1) -> dict: ...
