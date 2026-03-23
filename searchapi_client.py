"""Общий GET к SearchAPI.io (Bearer)."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

SEARCHAPI_SEARCH_URL = "https://www.searchapi.io/api/v1/search"


def searchapi_get(
    api_key: str,
    params: dict[str, str],
    *,
    timeout_sec: float = 60.0,
) -> dict[str, Any] | None:
    key = (api_key or "").strip()
    if not key:
        return None
    url = f"{SEARCHAPI_SEARCH_URL}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {key}",
            "Accept": "application/json",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace") if e.fp else ""
        return {"_http_error": e.code, "_http_body": body[:2000]}
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
        return None
