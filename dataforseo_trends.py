"""
DataForSEO — Google Trends Explore (Live).
Документация: https://docs.dataforseo.com/v3/keywords_data/google_trends/explore/live/
Авторизация: Basic Auth (login:password).
"""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.request
from typing import Any

DATAFORSEO_TRENDS_LIVE_URL = (
    "https://api.dataforseo.com/v3/keywords_data/google_trends/explore/live"
)

_TIME_RANGE_MAP: dict[str, str] = {
    "today 1-m": "past_30_days",
    "today 3-m": "past_90_days",
    "today 12-m": "past_12_months",
    "today 5-y": "past_5_years",
}

_GEO_TO_LOCATION: dict[str, str] = {
    "BR": "Brazil",
    "IN": "India",
    "PL": "Poland",
    "DE": "Germany",
    "UK": "United Kingdom",
    "GB": "United Kingdom",
    "CA": "Canada",
    "PT": "Portugal",
    "MX": "Mexico",
    "NG": "Nigeria",
    "PH": "Philippines",
    "US": "United States",
    "FR": "France",
    "IT": "Italy",
    "ES": "Spain",
    "NL": "Netherlands",
    "AU": "Australia",
    "RO": "Romania",
    "CZ": "Czech Republic",
    "DK": "Denmark",
    "GR": "Greece",
    "HU": "Hungary",
    "PE": "Peru",
    "CL": "Chile",
    "AR": "Argentina",
    "CO": "Colombia",
    "JP": "Japan",
    "UA": "Ukraine",
    "KR": "South Korea",
    "SE": "Sweden",
    "NO": "Norway",
    "FI": "Finland",
    "IE": "Ireland",
    "AT": "Austria",
    "CH": "Switzerland",
    "BE": "Belgium",
    "ZA": "South Africa",
    "NZ": "New Zealand",
    "SG": "Singapore",
    "MY": "Malaysia",
    "ID": "Indonesia",
    "TH": "Thailand",
    "VN": "Vietnam",
    "EG": "Egypt",
    "SA": "Saudi Arabia",
    "AE": "United Arab Emirates",
    "RU": "Russia",
    "TR": "Turkey",
}


def _basic_auth_header(login: str, password: str) -> str:
    cred = f"{login}:{password}"
    return "Basic " + base64.b64encode(cred.encode("utf-8")).decode("ascii")


def _resolve_time_range(searchapi_time: str) -> str:
    t = (searchapi_time or "").strip().lower()
    return _TIME_RANGE_MAP.get(t, "past_90_days")


def _resolve_location(geo: str) -> str | None:
    g = (geo or "").strip().upper()
    if not g or g in ("WORLDWIDE", "GLOBAL", "ALL", "WW"):
        return None
    return _GEO_TO_LOCATION.get(g)


def dataforseo_post(
    login: str,
    password: str,
    tasks: list[dict[str, Any]],
    *,
    timeout_sec: float = 60.0,
) -> dict[str, Any] | None:
    if not login or not password:
        return None
    body = json.dumps(tasks).encode("utf-8")
    req = urllib.request.Request(
        DATAFORSEO_TRENDS_LIVE_URL,
        data=body,
        headers={
            "Authorization": _basic_auth_header(login, password),
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw)
    except urllib.error.HTTPError as e:
        body_text = e.read().decode("utf-8", errors="replace") if e.fp else ""
        return {"_http_error": e.code, "_http_body": body_text[:2000]}
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
        return None


def fetch_trends_graph(
    *,
    login: str,
    password: str,
    query: str,
    geo: str = "",
    time_range: str = "today 3-m",
    timeout_sec: float = 60.0,
) -> dict[str, Any] | None:
    q = (query or "").strip()
    if not q:
        return None
    task: dict[str, Any] = {
        "keywords": [q],
        "time_range": _resolve_time_range(time_range),
        "item_types": ["google_trends_graph"],
    }
    loc = _resolve_location(geo)
    if loc:
        task["location_name"] = loc
    return dataforseo_post(login, password, [task], timeout_sec=timeout_sec)


def fetch_trends_map(
    *,
    login: str,
    password: str,
    query: str,
    geo: str = "",
    time_range: str = "today 3-m",
    timeout_sec: float = 60.0,
) -> dict[str, Any] | None:
    q = (query or "").strip()
    if not q:
        return None
    task: dict[str, Any] = {
        "keywords": [q],
        "time_range": _resolve_time_range(time_range),
        "item_types": ["google_trends_map"],
    }
    loc = _resolve_location(geo)
    if loc:
        task["location_name"] = loc
    return dataforseo_post(login, password, [task], timeout_sec=timeout_sec)


def extract_graph_series(payload: dict[str, Any]) -> list[float]:
    """Извлекает временной ряд interest values из ответа DataForSEO."""
    tasks = payload.get("tasks")
    if not isinstance(tasks, list) or not tasks:
        return []
    result = tasks[0].get("result")
    if not isinstance(result, list) or not result:
        return []
    items = result[0].get("items")
    if not isinstance(items, list):
        return []
    for item in items:
        if not isinstance(item, dict):
            continue
        if item.get("type") != "google_trends_graph":
            continue
        data = item.get("data")
        if not isinstance(data, list):
            continue
        series: list[float] = []
        for point in data:
            if not isinstance(point, dict):
                continue
            if point.get("missing_data"):
                continue
            vals = point.get("values")
            if isinstance(vals, list) and vals:
                v = vals[0]
                if v is not None:
                    try:
                        series.append(float(v))
                    except (TypeError, ValueError):
                        pass
        return series
    return []


def extract_map_top_geos(payload: dict[str, Any], limit: int = 5) -> list[str]:
    """Извлекает топ-регионы по интересу из google_trends_map."""
    tasks = payload.get("tasks")
    if not isinstance(tasks, list) or not tasks:
        return []
    result = tasks[0].get("result")
    if not isinstance(result, list) or not result:
        return []
    items = result[0].get("items")
    if not isinstance(items, list):
        return []
    for item in items:
        if not isinstance(item, dict):
            continue
        if item.get("type") != "google_trends_map":
            continue
        data = item.get("data")
        if not isinstance(data, list):
            continue
        scored: list[tuple[str, float]] = []
        for region in data:
            if not isinstance(region, dict):
                continue
            geo_id = region.get("geo_id") or ""
            vals = region.get("values")
            if not isinstance(vals, list) or not vals:
                continue
            v = vals[0]
            if v is None:
                continue
            try:
                score = float(v)
            except (TypeError, ValueError):
                continue
            geo_code = str(geo_id).strip()
            if "-" in geo_code:
                geo_code = geo_code.split("-")[0]
            if geo_code:
                scored.append((geo_code, score))
        scored.sort(key=lambda x: x[1], reverse=True)
        seen: set[str] = set()
        out: list[str] = []
        for code, _ in scored:
            if code not in seen:
                seen.add(code)
                out.append(code)
                if len(out) >= limit:
                    break
        return out
    return []
