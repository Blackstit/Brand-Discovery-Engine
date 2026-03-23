"""
Клиент RapidAPI: facebook-pages-scraper2 — поиск страниц/сущностей по ключевому слову.

Эндпоинт (как в документации RapidAPI):
  GET .../fetch_search_ads_keywords?query=...&country=ALL

Ключ: переменная окружения RAPIDAPI_KEY или аргумент в main.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

RAPIDAPI_HOST = "facebook-pages-scraper2.p.rapidapi.com"
FETCH_SEARCH_ADS_KEYWORDS_URL = (
    f"https://{RAPIDAPI_HOST}/fetch_search_ads_keywords"
)


def rapidapi_key_from_env() -> str | None:
    return os.environ.get("RAPIDAPI_KEY") or os.environ.get("RAPIDAPI_KEY_FACEBOOK")


def fetch_search_ads_keywords_json(
    query: str,
    *,
    country: str = "ALL",
    api_key: str | None = None,
    timeout_sec: float = 45.0,
) -> dict[str, Any] | None:
    """
    Возвращает распарсенный JSON или None при ошибке сети/HTTP/JSON.
    """
    key = api_key or rapidapi_key_from_env()
    if not key:
        return None
    q = urllib.parse.urlencode({"query": query.strip(), "country": country or "ALL"})
    url = f"{FETCH_SEARCH_ADS_KEYWORDS_URL}?{q}"
    req = urllib.request.Request(
        url,
        headers={
            "X-RapidAPI-Key": key,
            "X-RapidAPI-Host": RAPIDAPI_HOST,
            "Accept": "application/json",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw)
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
        return None


def extract_page_results(payload: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Достаёт список страниц из типичных вложенностей ответа API."""
    if not payload or not isinstance(payload, dict):
        return []
    candidates: list[Any] = []
    data = payload.get("data")
    if isinstance(data, dict):
        kr = data.get("keyword_results")
        if isinstance(kr, dict) and isinstance(kr.get("page_results"), list):
            candidates = kr["page_results"]
        elif isinstance(data.get("page_results"), list):
            candidates = data["page_results"]
    if not candidates:
        kr2 = payload.get("keyword_results")
        if isinstance(kr2, dict) and isinstance(kr2.get("page_results"), list):
            candidates = kr2["page_results"]
    out: list[dict[str, Any]] = []
    for item in candidates:
        if isinstance(item, dict):
            out.append(item)
    return out
