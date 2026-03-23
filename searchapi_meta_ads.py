"""
SearchAPI.io — Meta Ad Library (официальная обёртка над выдачей библиотеки рекламы).
Документация: https://www.searchapi.io/docs/meta-ad-library-api
"""

from __future__ import annotations

import os
from typing import Any

from searchapi_client import searchapi_get


def searchapi_key_from_env() -> str | None:
    k = os.environ.get("SEARCHAPI_API_KEY") or os.environ.get("SEARCHAPI_IO_API_KEY")
    return k.strip() if k and str(k).strip() else None


def fetch_meta_ad_library(
    *,
    api_key: str,
    query: str,
    country: str = "ALL",
    active_status: str = "active",
    ad_type: str = "all",
    timeout_sec: float = 60.0,
) -> dict[str, Any] | None:
    """
    GET /api/v1/search?engine=meta_ad_library&q=...
    Авторизация: Bearer (как в доке SearchAPI).
    """
    key = api_key.strip()
    if not key or not query.strip():
        return None
    params: dict[str, str] = {
        "engine": "meta_ad_library",
        "q": query.strip(),
        "country": (country or "ALL").strip() or "ALL",
        "active_status": active_status or "active",
        "ad_type": ad_type or "all",
    }
    return searchapi_get(key, params, timeout_sec=timeout_sec)
