"""
Apify Facebook Ads Scraper — альтернативный источник данных Meta Ad Library.

Использует Actor apify/facebook-ads-scraper через REST API:
  1) POST /v2/acts/apify~facebook-ads-scraper/runs  — запуск
  2) GET  /v2/acts/.../runs/{runId}                  — опрос статуса
  3) GET  /v2/datasets/{datasetId}/items              — получение результатов

Документация:
  Actor:  https://apify.com/apify/facebook-ads-scraper
  API:    https://docs.apify.com/api/v2
"""

from __future__ import annotations

import json
import time
import urllib.request
import urllib.error
import urllib.parse
from typing import Any

ACTOR_ID = "apify~facebook-ads-scraper"
APIFY_BASE = "https://api.apify.com/v2"

_AD_LIBRARY_URL_TPL = (
    "https://www.facebook.com/ads/library/"
    "?active_status={active_status}&ad_type={ad_type}"
    "&country={country}&q={query}&search_type=keyword_unordered"
)


def _build_ad_library_url(
    query: str,
    country: str = "ALL",
    active_status: str = "active",
    ad_type: str = "all",
) -> str:
    return _AD_LIBRARY_URL_TPL.format(
        active_status=urllib.parse.quote(active_status, safe=""),
        ad_type=urllib.parse.quote(ad_type, safe=""),
        country=urllib.parse.quote(country, safe=""),
        query=urllib.parse.quote(query, safe=""),
    )


def _api_url(path: str, token: str, **params: str) -> str:
    qs = urllib.parse.urlencode({"token": token, **params})
    return f"{APIFY_BASE}{path}?{qs}"


def _json_request(
    url: str,
    *,
    method: str = "GET",
    body: bytes | None = None,
    timeout: float = 30.0,
) -> dict[str, Any] | list[dict[str, Any]] | None:
    req = urllib.request.Request(url, method=method)
    if body is not None:
        req.add_header("Content-Type", "application/json")
        req.data = body
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_body = ""
        try:
            err_body = e.read().decode("utf-8", errors="replace")[:300]
        except Exception:
            pass
        print(f"[apify_meta_ads] HTTP {e.code}: {err_body}")
        return None
    except (urllib.error.URLError, OSError, json.JSONDecodeError) as e:
        print(f"[apify_meta_ads] request error: {e}")
        return None


def start_run(
    token: str,
    query: str,
    *,
    country: str = "ALL",
    active_status: str = "active",
    ad_type: str = "all",
    max_ads: int = 50,
) -> tuple[str | None, str | None]:
    """Запускает Actor. Возвращает (run_id, dataset_id) или (None, None)."""
    ad_url = _build_ad_library_url(query, country, active_status, ad_type)
    payload = json.dumps({
        "startUrls": [{"url": ad_url}],
        "maxAds": max_ads,
    }).encode("utf-8")
    url = _api_url(f"/acts/{ACTOR_ID}/runs", token)
    resp = _json_request(url, method="POST", body=payload, timeout=30.0)
    if not resp or not isinstance(resp, dict):
        return None, None
    data = resp.get("data", {})
    return data.get("id"), data.get("defaultDatasetId")


def poll_run(
    token: str,
    run_id: str,
    *,
    poll_interval: float = 10.0,
    max_wait: float = 600.0,
) -> str:
    """Ждёт завершения run. Возвращает финальный статус."""
    url = _api_url(f"/acts/{ACTOR_ID}/runs/{run_id}", token)
    deadline = time.monotonic() + max_wait
    while time.monotonic() < deadline:
        resp = _json_request(url, timeout=15.0)
        status = "UNKNOWN"
        if resp and isinstance(resp, dict):
            status = resp.get("data", {}).get("status", "UNKNOWN")
        if status in ("SUCCEEDED", "FAILED", "TIMED-OUT", "ABORTED"):
            return status
        time.sleep(poll_interval)
    return "POLL_TIMEOUT"


def fetch_dataset_items(
    token: str,
    dataset_id: str,
    *,
    limit: int = 200,
    timeout: float = 30.0,
) -> list[dict[str, Any]]:
    """Забирает items из dataset."""
    url = _api_url(
        f"/datasets/{dataset_id}/items",
        token,
        format="json",
        limit=str(limit),
    )
    resp = _json_request(url, timeout=timeout)
    if isinstance(resp, list):
        return resp
    return []


def fetch_meta_ads_apify(
    *,
    token: str,
    query: str,
    country: str = "ALL",
    active_status: str = "active",
    ad_type: str = "all",
    max_ads: int = 50,
    poll_interval: float = 10.0,
    max_wait: float = 600.0,
) -> list[dict[str, Any]] | None:
    """
    Полный цикл: запуск → ожидание → получение результатов.
    Возвращает список объявлений или None при ошибке.
    """
    tok = token.strip()
    if not tok or not query.strip():
        return None

    run_id, dataset_id = start_run(
        tok, query.strip(),
        country=country,
        active_status=active_status,
        ad_type=ad_type,
        max_ads=max_ads,
    )
    if not run_id or not dataset_id:
        return None

    status = poll_run(tok, run_id, poll_interval=poll_interval, max_wait=max_wait)
    if status != "SUCCEEDED":
        items = fetch_dataset_items(tok, dataset_id, limit=max_ads)
        if items:
            return items
        return None

    return fetch_dataset_items(tok, dataset_id, limit=max_ads)


def extract_page_ids(ads: list[dict[str, Any]]) -> set[str]:
    ids: set[str] = set()
    for ad in ads:
        pid = ad.get("pageID") or ad.get("pageId")
        if pid:
            ids.add(str(pid))
    return ids


def extract_ad_archive_ids(ads: list[dict[str, Any]]) -> set[str]:
    ids: set[str] = set()
    for ad in ads:
        aid = ad.get("adArchiveID") or ad.get("adArchiveId")
        if aid:
            ids.add(str(aid))
    return ids


def extract_page_names(ads: list[dict[str, Any]], limit: int = 10) -> list[str]:
    seen: set[str] = set()
    names: list[str] = []
    for ad in ads:
        snap = ad.get("snapshot")
        if not isinstance(snap, dict):
            continue
        nm = (snap.get("pageName") or "").strip()
        if nm and nm not in seen:
            seen.add(nm)
            names.append(nm)
            if len(names) >= limit:
                break
    return names


def extract_admin_countries(ads: list[dict[str, Any]]) -> dict[str, int]:
    """Собирает adminCountryCounts по всем объявлениям."""
    totals: dict[str, int] = {}
    for ad in ads:
        pi = ad.get("pageInfo")
        if not isinstance(pi, dict):
            continue
        page = pi.get("page")
        if not isinstance(page, dict):
            continue
        pti = page.get("pagesTransparencyInfo")
        if not isinstance(pti, dict):
            continue
        al = pti.get("adminLocations")
        if not isinstance(al, dict):
            continue
        for entry in al.get("adminCountryCounts", []):
            if not isinstance(entry, dict):
                continue
            c = entry.get("country", {})
            iso = (c.get("isoName") or "").strip() if isinstance(c, dict) else ""
            cnt = entry.get("count", 0)
            if iso:
                totals[iso] = totals.get(iso, 0) + int(cnt or 0)
    return totals
