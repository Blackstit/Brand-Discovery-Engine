"""
SearchAPI.io — Google Trends.
Документация: https://www.searchapi.io/docs/google-trends
"""

from __future__ import annotations

from typing import Any

from searchapi_client import searchapi_get


def _geo_query_param(geo: str) -> dict[str, str]:
    """
    SearchAPI отклоняет geo=Worldwide (400). Для глобального охвата параметр не передаём.
    """
    g = (geo or "").strip()
    if not g or g.lower() in ("worldwide", "global", "all"):
        return {}
    return {"geo": g}


def fetch_google_trends_timeseries(
    *,
    api_key: str,
    query: str,
    geo: str = "Worldwide",
    time_range: str = "today 3-m",
    timeout_sec: float = 60.0,
) -> dict[str, Any] | None:
    q = (query or "").strip()
    if not q:
        return None
    params = {
        "engine": "google_trends",
        "q": q,
        "data_type": "TIMESERIES",
        "time": (time_range or "today 3-m").strip() or "today 3-m",
    }
    params.update(_geo_query_param(geo))
    return searchapi_get(api_key, params, timeout_sec=timeout_sec)


def fetch_google_trends_geo_map(
    *,
    api_key: str,
    query: str,
    geo: str = "Worldwide",
    time_range: str = "today 3-m",
    region: str = "COUNTRY",
    timeout_sec: float = 60.0,
) -> dict[str, Any] | None:
    q = (query or "").strip()
    if not q:
        return None
    params = {
        "engine": "google_trends",
        "q": q,
        "data_type": "GEO_MAP",
        "time": (time_range or "today 3-m").strip() or "today 3-m",
        "region": region or "COUNTRY",
    }
    params.update(_geo_query_param(geo))
    return searchapi_get(api_key, params, timeout_sec=timeout_sec)


def extract_interest_series(payload: dict[str, Any], query_label: str) -> list[float]:
    """Из interest_over_time.timeline_data вытаскивает ряд extracted_value для запроса."""
    iot = payload.get("interest_over_time") or {}
    timeline = iot.get("timeline_data") or []
    if not isinstance(timeline, list):
        return []
    ql = (query_label or "").strip().lower()
    out: list[float] = []
    for row in timeline:
        if not isinstance(row, dict):
            continue
        vals = row.get("values") or []
        if not isinstance(vals, list):
            continue
        picked: float | None = None
        for v in vals:
            if not isinstance(v, dict):
                continue
            qn = str(v.get("query") or "").strip().lower()
            if ql and qn and qn != ql:
                continue
            ev = v.get("extracted_value")
            if ev is None:
                try:
                    raw = str(v.get("value", "0")).replace("%", "").strip()
                    ev = float(raw) if raw else None
                except ValueError:
                    ev = None
            if ev is not None:
                try:
                    picked = float(ev)
                except (TypeError, ValueError):
                    continue
                break
        if picked is None and len(vals) == 1 and isinstance(vals[0], dict):
            v = vals[0]
            ev = v.get("extracted_value")
            if ev is not None:
                try:
                    picked = float(ev)
                except (TypeError, ValueError):
                    pass
        if picked is not None:
            out.append(picked)
    return out


def extract_top_region_geos(payload: dict[str, Any], query_label: str, limit: int = 5) -> list[str]:
    rows = payload.get("interest_by_region") or []
    if not isinstance(rows, list):
        return []
    ql = (query_label or "").strip().lower()
    scores: dict[str, float] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        geo = row.get("geo")
        if not geo:
            continue
        geo_s = str(geo).strip()
        vals = row.get("values") or []
        if not isinstance(vals, list):
            continue
        for v in vals:
            if not isinstance(v, dict):
                continue
            qn = str(v.get("query") or "").strip().lower()
            if ql and qn and qn != ql:
                continue
            ev = v.get("extracted_value")
            if ev is None:
                continue
            try:
                scores[geo_s] = max(scores.get(geo_s, 0.0), float(ev))
            except (TypeError, ValueError):
                pass
            break
    ordered = sorted(scores.keys(), key=lambda g: scores[g], reverse=True)
    return ordered[:limit]
