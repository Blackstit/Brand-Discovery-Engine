"""
SearchAPI.io — TikTok Ads Library.
Документация: https://www.searchapi.io/docs/tiktok-ads-library-api
"""

from __future__ import annotations

from typing import Any

from searchapi_client import searchapi_get


def fetch_tiktok_ads_library(
    *,
    api_key: str,
    query: str,
    country: str = "ALL",
    time_period: str = "",
    sort_by: str = "last_shown_date_newest_to_oldest",
    timeout_sec: float = 60.0,
) -> dict[str, Any] | None:
    """
    GET /api/v1/search?engine=tiktok_ads_library&q=...
    """
    key = api_key.strip()
    if not key or not (query or "").strip():
        return None
    params: dict[str, str] = {
        "engine": "tiktok_ads_library",
        "q": query.strip(),
        "sort_by": sort_by or "last_shown_date_newest_to_oldest",
    }
    c = (country or "ALL").strip()
    if c and c.upper() != "ALL":
        params["country"] = c.lower()
    tp = (time_period or "").strip()
    if tp:
        params["time_period"] = tp
    return searchapi_get(key, params, timeout_sec=timeout_sec)
