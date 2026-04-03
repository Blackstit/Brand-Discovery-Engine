"""
Brand Discovery Engine (концепт + частичная автоматизация)
==========================================================
Объединяет сигналы: реклама (spy), поиск/SEO, тренды, анкоры на донорах.
Выход: скор 0–100, уровень перспективности, текстовый вывод и CSV.

Реклама / Meta: RapidAPI (страницы по ключу), SearchAPI.io Meta Ad Library, или мок
(см. data_sources.ads.primary_source в config).

Тренды: data_sources.trends.mode = mock | searchapi (SearchAPI.io Google Trends, тот же api_keys.searchapi).

Остальные источники поиска/SEO — моки (Ahrefs/Semrush, Keywordtool).

Сигнал по ссылкам — link_collector.RealLinkCollector (MOCK на реальной базе доноров).

Настройки: config.example.json → config.json (все ключи из ТЗ: реклама, Ahrefs/Semrush,
Keywordtool, Meta Ads Library, spy, доноры, OpenAI — см. app_config.py и data_sources).
Запуск меню: python main.py --ui
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
import statistics
import urllib.request
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

from app_config import AppConfig, load_merged_config
from link_collector import BrandLinkProfile, RealLinkCollector, default_donors_path
from rapidapi_facebook_pages import (
    extract_page_results,
    fetch_search_ads_keywords_json,
    rapidapi_key_from_env,
)
from searchapi_google_trends import (
    extract_interest_series,
    extract_top_region_geos,
    fetch_google_trends_geo_map,
    fetch_google_trends_timeseries,
)
from searchapi_meta_ads import fetch_meta_ad_library
from searchapi_tiktok_ads import fetch_tiktok_ads_library
from apify_meta_ads import (
    extract_ad_archive_ids,
    extract_admin_countries,
    extract_page_ids,
    extract_page_names,
    fetch_meta_ads_apify,
)
from dataforseo_trends import (
    extract_graph_series,
    extract_map_top_geos,
    fetch_trends_graph,
    fetch_trends_map,
)


# ─── Структуры сигналов (по каналам) ───────────────────────────────────────


@dataclass
class AdSpySignal:
    """Сигнал по рекламе / присутствию бренда: мок или RapidAPI (страницы по ключу)."""

    brand: str
    primary_geo: str
    geos_active: list[str]
    creatives_count: int
    unique_advertisers: int
    momentum_30d: str  # "рост" | "стабильно" | "спад"
    notes: str = ""
    data_source: str = "mock"  # mock | rapidapi_facebook_pages | mock_fallback | searchapi_meta_ad_library | apify_meta
    fb_pages_count: int = 0
    ads_library_pages_found: int = 0
    ads_library_ads_fetched: int = 0
    ads_library_unique_ad_ids: int = 0
    tiktok_ads_fetched: int = 0
    tiktok_unique_advertisers: int = 0


@dataclass
class SearchSeoSignal:
    """Брендовый спрос: DataForSEO Keywords Data или mock."""

    brand: str
    primary_geo: str
    brand_query_volume: int
    keyword_difficulty: int
    volume_yoy_pct: float
    notes: str = ""
    data_source: str = "mock"


@dataclass
class TrendSignal:
    """Устойчивость интереса: мок или SearchAPI.io Google Trends."""

    brand: str
    sustainability: str  # "устойчивый" | "всплеск" | "просадка"
    new_geos_last_90d: list[str]
    interest_change_90d_pct: float
    notes: str = ""
    data_source: str = "mock"  # mock | searchapi_google_trends


@dataclass
class LinkSignalSummary:
    """Агрегат по донорам (из BrandLinkProfile)."""

    total_anchors: int
    unique_donors: int
    dr_weighted_sum: float
    top_donors_sample: str


@dataclass
class BrandVerdict:
    brand: str
    primary_geo: str
    score: float
    tier: str
    recommendation: str
    narrative_ru: str
    ad_spy: AdSpySignal
    search: SearchSeoSignal
    trend: TrendSignal
    links: LinkSignalSummary
    subscores: dict[str, float] = field(default_factory=dict)
    risk_flags: list[str] = field(default_factory=list)


# ─── Мок-провайдеры (заменяются реальными клиентами API) ────────────────────

_GEOS_POOL = ["BR", "IN", "PL", "DE", "UK", "CA", "PT", "MX", "NG", "PH"]

# Имитация «сырого» списка брендов из рекламных выгрузок / партнёрских фидов
_SPY_BRAND_SEED_POOL = [
    "bet365",
    "Betano",
    "Parimatch",
    "Stake",
    "1xBet",
    "LeoVegas",
    "Dream11",
    "10Cric",
    "KTO",
    "LvBet",
    "STS",
    "Sportingbet",
    "Fortuna",
    "Betfair",
    "Unibet",
    "888casino",
    "Pin-Up",
    "Mostbet",
    "BC.Game",
    "Roobet",
]


def mock_discovered_brands_from_spy(*, limit: int = 12, seed: int = 42) -> list[str]:
    """
    Первый этап пайплайна (мок): какие бренды чаще встречаются в выгрузке ad intelligence.
    В проде: парсинг Meta Ads Library / ответ API spy-сервиса → нормализация названий.
    """
    r = random.Random(seed)
    k = min(limit, len(_SPY_BRAND_SEED_POOL))
    return r.sample(_SPY_BRAND_SEED_POOL, k=k)


def _brand_rng(brand: str, salt: str) -> random.Random:
    h = hash((brand.lower(), salt)) % 2**32
    return random.Random(h)


def mock_ad_spy(brand: str) -> AdSpySignal:
    r = _brand_rng(brand, "ads")
    geos = r.sample(_GEOS_POOL, k=r.randint(2, 5))
    primary = geos[0]
    creatives = int(20 + r.random() * 400)
    advertisers = max(1, int(creatives / (8 + r.random() * 25)))
    mom_roll = r.random()
    momentum = "рост" if mom_roll > 0.55 else ("стабильно" if mom_roll > 0.25 else "спад")
    notes = (
        f"Оценка частоты появления креативов с брендом в выбранных GEO; "
        f"динамика 30д: {momentum}."
    )
    return AdSpySignal(
        brand=brand,
        primary_geo=primary,
        geos_active=sorted(geos),
        creatives_count=creatives,
        unique_advertisers=advertisers,
        momentum_30d=momentum,
        notes=notes,
        data_source="mock",
        fb_pages_count=0,
    )


# --- RapidAPI: страницы Facebook по ключевому слову (не равно Ads Library, но полезный сигнал) ---

_FB_NAME_TO_GEO: dict[str, str] = {
    "romania": "RO",
    "portugal": "PT",
    "deutschland": "DE",
    "germany": "DE",
    "czech republic": "CZ",
    "czechia": "CZ",
    "danmark": "DK",
    "denmark": "DK",
    "spain": "ES",
    "españa": "ES",
    "brazil": "BR",
    "brasil": "BR",
    "mexico": "MX",
    "méxico": "MX",
    "india": "IN",
    "poland": "PL",
    "polska": "PL",
    "philippines": "PH",
    "nigeria": "NG",
    "canada": "CA",
    "united kingdom": "UK",
    "france": "FR",
    "italy": "IT",
    "italia": "IT",
    "netherlands": "NL",
    "australia": "AU",
    "greece": "GR",
    "hungary": "HU",
    "peru": "PE",
    "perú": "PE",
    "chile": "CL",
    "argentina": "AR",
    "colombia": "CO",
    "japan": "JP",
    "日本": "JP",
    "ukraine": "UA",
    "україна": "UA",
    "korea": "KR",
    "sweden": "SE",
    "sverige": "SE",
    "norway": "NO",
    "norge": "NO",
    "finland": "FI",
    "ireland": "IE",
    "austria": "AT",
    "österreich": "AT",
    "switzerland": "CH",
    "schweiz": "CH",
    "belgium": "BE",
    "belgië": "BE",
    "south africa": "ZA",
    "new zealand": "NZ",
    "singapore": "SG",
    "malaysia": "MY",
    "indonesia": "ID",
    "thailand": "TH",
    "vietnam": "VN",
    "egypt": "EG",
    "saudi arabia": "SA",
    "uae": "AE",
    "emirates": "AE",
}


def _infer_geo_from_fb_page(page: dict[str, Any], brand: str) -> str | None:
    cc = page.get("country")
    if cc is not None and str(cc).strip() and str(cc).lower() != "null":
        s = str(cc).strip().upper()
        if len(s) == 2:
            return s
    name = (page.get("name") or "").strip()
    if not name:
        return None
    tail = name.lower()
    b = brand.lower().strip()
    if tail.startswith(b):
        tail = tail[len(b) :].strip(" -–—:|")
    for key, code in sorted(_FB_NAME_TO_GEO.items(), key=lambda kv: -len(kv[0])):
        if key in tail:
            return code
    return None


def ad_spy_from_facebook_pages(
    brand: str,
    pages: list[dict[str, Any]],
    country_param: str,
) -> AdSpySignal:
    """
    Ответ API — страницы по ключу; используем как прокси присутствия бренда в экосистеме Meta.
    """
    n = len(pages)
    likes_total = 0
    ig_total = 0
    per_geo: dict[str, int] = {}
    preview_names: list[str] = []
    for p in pages:
        try:
            likes = int(float(p.get("likes") or 0))
        except (TypeError, ValueError):
            likes = 0
        likes_total += likes
        try:
            ig_total += int(float(p.get("ig_followers") or 0))
        except (TypeError, ValueError):
            pass
        g = _infer_geo_from_fb_page(p, brand)
        if g:
            per_geo[g] = per_geo.get(g, 0) + likes
        nm = (p.get("name") or "").strip()
        if nm and len(preview_names) < 4:
            preview_names.append(nm)

    cp = (country_param or "ALL").upper()
    if per_geo:
        primary_geo = max(per_geo, key=lambda k: per_geo[k])
        geos_active = sorted(per_geo.keys())
    elif cp != "ALL":
        primary_geo = cp[:2] if len(cp) == 2 else cp
        geos_active = [primary_geo]
    else:
        primary_geo = "WW"
        geos_active = ["WW"]

    visibility = likes_total // 2000 + ig_total // 5000
    creatives_count = int(min(900, max(n * 10, visibility + n * 6)))
    unique_advertisers = max(1, n)
    momentum = "стабильно"
    names_hint = ", ".join(preview_names[:3]) if preview_names else "—"
    notes = (
        f"RapidAPI facebook-pages-scraper2: по запросу «{brand}» (country={cp}) "
        f"найдено {n} страниц; суммарно ~{likes_total} лайков FB, ~{ig_total} подписчиков IG. "
        f"Примеры: {names_hint}. Динамика 30д по API недоступна — в скоринге рекламы: «стабильно»."
    )
    return AdSpySignal(
        brand=brand,
        primary_geo=primary_geo,
        geos_active=geos_active,
        creatives_count=creatives_count,
        unique_advertisers=unique_advertisers,
        momentum_30d=momentum,
        notes=notes,
        data_source="rapidapi_facebook_pages",
        fb_pages_count=n,
    )


def _parse_iso_utc(val: Any) -> datetime | None:
    if val is None:
        return None
    s = str(val).strip()
    if not s:
        return None
    s = s.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(s[:32])
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _momentum_from_ad_start_dates(ads: list[dict[str, Any]]) -> str:
    if not ads:
        return "стабильно"
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=30)
    recent = 0
    for ad in ads:
        dt = _parse_iso_utc(ad.get("start_date"))
        if dt and dt >= cutoff:
            recent += 1
    ratio = recent / max(len(ads), 1)
    if ratio >= 0.35:
        return "рост"
    if ratio <= 0.08 and len(ads) >= 5:
        return "спад"
    return "стабильно"


def ad_spy_from_searchapi_meta(
    brand: str,
    payload: dict[str, Any],
    country_param: str,
) -> AdSpySignal | None:
    ads = payload.get("ads")
    if not isinstance(ads, list) or not ads:
        return None
    si = payload.get("search_information")
    total_results = None
    if isinstance(si, dict):
        total_results = si.get("total_results")

    page_ids: set[str] = set()
    ad_ids: set[str] = set()
    names: list[str] = []
    for ad in ads:
        if not isinstance(ad, dict):
            continue
        pid = ad.get("page_id")
        if pid is not None:
            page_ids.add(str(pid))
        aid = ad.get("ad_archive_id")
        if aid is not None:
            ad_ids.add(str(aid))
        nm = (ad.get("page_name") or "").strip()
        if nm and nm not in names:
            names.append(nm)

    mom = _momentum_from_ad_start_dates([a for a in ads if isinstance(a, dict)])
    cp = (country_param or "ALL").strip() or "ALL"
    primary = cp if cp != "ALL" else "ALL"
    geos = [primary]

    tr = int(total_results) if isinstance(total_results, int) else len(ads)
    creatives_count = int(min(900, max(len(ads) * 3, tr, len(page_ids) * 8)))
    unique_advertisers = max(1, len(page_ids))

    names_hint = ", ".join(names[:4]) if names else "—"
    notes = (
        f"SearchAPI.io Meta Ad Library (док: https://www.searchapi.io/docs/meta-ad-library-api): "
        f"в ответе объявлений {len(ads)}; уникальных page_id {len(page_ids)}, ad_archive_id {len(ad_ids)}; "
        f"total_results (API) {total_results if total_results is not None else '—'}; "
        f"country={cp}. Примеры страниц: {names_hint}. Эвристика 30д по start_date: {mom}."
    )
    return AdSpySignal(
        brand=brand,
        primary_geo=primary,
        geos_active=geos,
        creatives_count=creatives_count,
        unique_advertisers=unique_advertisers,
        momentum_30d=mom,
        notes=notes,
        data_source="searchapi_meta_ad_library",
        fb_pages_count=len(page_ids),
        ads_library_pages_found=len(page_ids),
        ads_library_ads_fetched=len(ads),
        ads_library_unique_ad_ids=len(ad_ids),
    )


def ad_spy_from_apify(
    brand: str,
    ads: list[dict[str, Any]],
    country_param: str,
) -> AdSpySignal | None:
    """Парсит данные Apify Facebook Ads Scraper → AdSpySignal."""
    if not ads:
        return None

    page_ids = extract_page_ids(ads)
    ad_ids = extract_ad_archive_ids(ads)
    names = extract_page_names(ads, limit=5)
    admin_countries = extract_admin_countries(ads)

    active_count = sum(1 for a in ads if a.get("isActive"))
    start_dates: list[str] = []
    for a in ads:
        sd = a.get("startDateFormatted")
        if sd:
            start_dates.append(str(sd))

    mom = _momentum_from_ad_start_dates(
        [{"start_date": sd} for sd in start_dates]
    )

    cp = (country_param or "ALL").strip() or "ALL"
    if admin_countries:
        primary = max(admin_countries, key=lambda k: admin_countries[k])
        geos = sorted(admin_countries.keys())
    elif cp != "ALL":
        primary = cp
        geos = [primary]
    else:
        primary = "ALL"
        geos = ["ALL"]

    creatives_count = int(min(900, max(len(ads) * 3, len(page_ids) * 8)))
    unique_advertisers = max(1, len(page_ids))

    names_hint = ", ".join(names[:4]) if names else "—"
    admin_hint = ", ".join(f"{k}:{v}" for k, v in sorted(admin_countries.items(), key=lambda x: -x[1])[:5])
    notes = (
        f"Apify Facebook Ads Scraper (apify/facebook-ads-scraper): "
        f"объявлений {len(ads)} (активных {active_count}), уникальных page_id {len(page_ids)}, "
        f"ad_archive_id {len(ad_ids)}; country={cp}. "
        f"Страны админов: {admin_hint or '—'}. "
        f"Примеры страниц: {names_hint}. Эвристика 30д по start_date: {mom}."
    )
    return AdSpySignal(
        brand=brand,
        primary_geo=primary,
        geos_active=geos,
        creatives_count=creatives_count,
        unique_advertisers=unique_advertisers,
        momentum_30d=mom,
        notes=notes,
        data_source="apify_meta",
        fb_pages_count=len(page_ids),
        ads_library_pages_found=len(page_ids),
        ads_library_ads_fetched=len(ads),
        ads_library_unique_ad_ids=len(ad_ids),
    )


def _apify_meta_ad_signal(brand: str, app_cfg: AppConfig) -> AdSpySignal | None:
    tok = (app_cfg.apify_token or "").strip()
    if not tok:
        return None
    ads = fetch_meta_ads_apify(
        token=tok,
        query=brand,
        country=app_cfg.searchapi_meta_country,
        active_status=app_cfg.searchapi_meta_active_status,
        ad_type=app_cfg.searchapi_meta_ad_type,
        max_ads=app_cfg.apify_max_ads,
        poll_interval=app_cfg.apify_poll_interval,
        max_wait=app_cfg.apify_max_wait,
    )
    if not ads:
        return None
    return ad_spy_from_apify(brand, ads, app_cfg.searchapi_meta_country)


def _searchapi_meta_ad_signal(brand: str, app_cfg: AppConfig) -> AdSpySignal | None:
    key = (app_cfg.searchapi_api_key or "").strip()
    if not key:
        return None
    payload = fetch_meta_ad_library(
        api_key=key,
        query=brand,
        country=app_cfg.searchapi_meta_country,
        active_status=app_cfg.searchapi_meta_active_status,
        ad_type=app_cfg.searchapi_meta_ad_type,
        timeout_sec=app_cfg.searchapi_timeout_sec,
    )
    if not payload:
        return None
    if payload.get("_http_error"):
        return None
    sig = ad_spy_from_searchapi_meta(brand, payload, app_cfg.searchapi_meta_country)
    return sig


def _tiktok_momentum_from_ads(ads: list[dict[str, Any]]) -> str:
    if not ads:
        return "стабильно"
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=30)
    recent = 0
    for ad in ads:
        if not isinstance(ad, dict):
            continue
        dt = _parse_iso_utc(ad.get("last_shown_datetime")) or _parse_iso_utc(ad.get("first_shown_datetime"))
        if dt and dt >= cutoff:
            recent += 1
    ratio = recent / max(len(ads), 1)
    if ratio >= 0.35:
        return "рост"
    if ratio <= 0.08 and len(ads) >= 5:
        return "спад"
    return "стабильно"


def enrich_ad_spy_with_tiktok(sig: AdSpySignal, brand: str, app_cfg: AppConfig) -> AdSpySignal:
    """Дополняет сигнал рекламы данными TikTok Ads Library (тот же ключ SearchAPI)."""
    if not app_cfg.searchapi_tiktok_enabled:
        return sig
    key = (app_cfg.searchapi_api_key or "").strip()
    if not key:
        return replace(sig, notes=sig.notes + " TikTok Ads Library: нет ключа SearchAPI.")
    payload = fetch_tiktok_ads_library(
        api_key=key,
        query=brand,
        country=app_cfg.searchapi_tiktok_country,
        time_period=app_cfg.searchapi_tiktok_time_period,
        sort_by=app_cfg.searchapi_tiktok_sort_by,
        timeout_sec=app_cfg.searchapi_tiktok_timeout_sec,
    )
    if not payload:
        return replace(sig, notes=sig.notes + " TikTok Ads Library: пустой ответ.")
    if isinstance(payload.get("_http_error"), int):
        code = payload.get("_http_error")
        return replace(sig, notes=sig.notes + f" TikTok Ads Library: HTTP {code}.")
    ads_raw = payload.get("ads")
    if not isinstance(ads_raw, list) or not ads_raw:
        return replace(sig, notes=sig.notes + " TikTok Ads Library: объявлений в выдаче нет.")
    ads: list[dict[str, Any]] = [a for a in ads_raw if isinstance(a, dict)]
    n = len(ads)
    adv_names: set[str] = set()
    for a in ads:
        nm = (a.get("advertiser") or "").strip()
        if nm:
            adv_names.add(nm)
    u = len(adv_names)
    tt_mom = _tiktok_momentum_from_ads(ads)
    mom_rank = {"спад": 0, "стабильно": 1, "рост": 2}
    merged_mom = max(
        [sig.momentum_30d, tt_mom],
        key=lambda m: mom_rank.get(m, 1),
    )
    si = payload.get("search_information")
    total_results = si.get("total_results") if isinstance(si, dict) else None

    extra_creative = min(n, 300)
    new_creatives = sig.creatives_count + extra_creative
    new_adv = max(sig.unique_advertisers, u, 1)

    tt_note = (
        f"TikTok Ads Library (SearchAPI.io): в выборке {n} объявлений, уникальных рекламодателей (имена) ~{u}; "
        f"total_results (API) {total_results if total_results is not None else '—'}; "
        f"эвристика активности 30д по last_shown: {tt_mom}."
    )
    new_notes = (sig.notes + " " + tt_note).strip()

    new_source = sig.data_source
    if sig.data_source == "searchapi_meta_ad_library":
        new_source = "searchapi_meta_tiktok"
    elif sig.data_source == "apify_meta":
        new_source = "apify_meta_tiktok"
    elif sig.data_source == "rapidapi_facebook_pages":
        new_source = "rapidapi_facebook_tiktok"
    elif sig.data_source in ("mock", "mock_fallback"):
        new_source = "searchapi_tiktok_only"

    return replace(
        sig,
        creatives_count=new_creatives,
        unique_advertisers=new_adv,
        momentum_30d=merged_mom,
        notes=new_notes,
        data_source=new_source,
        tiktok_ads_fetched=n,
        tiktok_unique_advertisers=u,
    )


def _rapidapi_ad_signal(
    brand: str,
    fb_country: str,
    rapidapi_key: str | None,
    use_rapidapi: bool,
) -> AdSpySignal | None:
    if not use_rapidapi:
        return None
    key = (rapidapi_key or "").strip() or None
    if not key:
        return None
    payload = fetch_search_ads_keywords_json(brand, country=fb_country, api_key=key)
    pages = extract_page_results(payload)
    if pages:
        return ad_spy_from_facebook_pages(brand, pages, fb_country)
    return None


def fetch_ad_spy_signal(
    brand: str,
    *,
    fb_country: str = "ALL",
    rapidapi_key: str | None = None,
    use_rapidapi: bool = True,
    app_cfg: AppConfig | None = None,
) -> AdSpySignal:
    """
    Источник рекламы: data_sources.ads.primary_source — rapidapi | searchapi_meta | mock.
    """
    src = "rapidapi"
    if app_cfg is not None:
        src = (app_cfg.ads_primary_source or "rapidapi").strip().lower()
    if src not in ("rapidapi", "searchapi_meta", "apify_meta", "mock"):
        src = "rapidapi"

    if src == "mock":
        return mock_ad_spy(brand)

    if src == "apify_meta":

        def _with_tiktok_ap(s: AdSpySignal) -> AdSpySignal:
            if app_cfg is not None:
                return enrich_ad_spy_with_tiktok(s, brand, app_cfg)
            return s

        if app_cfg is None:
            fb = mock_ad_spy(brand)
            return AdSpySignal(
                brand=fb.brand,
                primary_geo=fb.primary_geo,
                geos_active=fb.geos_active,
                creatives_count=fb.creatives_count,
                unique_advertisers=fb.unique_advertisers,
                momentum_30d=fb.momentum_30d,
                notes=fb.notes + " Режим apify_meta: нет AppConfig.",
                data_source="mock",
                fb_pages_count=0,
            )
        ap = _apify_meta_ad_signal(brand, app_cfg)
        if ap is not None:
            return _with_tiktok_ap(ap)
        sq = _searchapi_meta_ad_signal(brand, app_cfg)
        if sq is not None:
            return _with_tiktok_ap(
                replace(sq, notes=sq.notes + " Fallback: Apify Actor не дал результатов.")
            )
        fb = mock_ad_spy(brand)
        return _with_tiktok_ap(
            AdSpySignal(
                brand=fb.brand,
                primary_geo=fb.primary_geo,
                geos_active=fb.geos_active,
                creatives_count=fb.creatives_count,
                unique_advertisers=fb.unique_advertisers,
                momentum_30d=fb.momentum_30d,
                notes=fb.notes + " Apify Meta: нет данных, SearchAPI.io тоже.",
                data_source="mock_fallback",
                fb_pages_count=0,
            )
        )

    if src == "searchapi_meta":

        def _with_tiktok(s: AdSpySignal) -> AdSpySignal:
            if app_cfg is not None:
                return enrich_ad_spy_with_tiktok(s, brand, app_cfg)
            return s

        if app_cfg is None:
            fb = mock_ad_spy(brand)
            return AdSpySignal(
                brand=fb.brand,
                primary_geo=fb.primary_geo,
                geos_active=fb.geos_active,
                creatives_count=fb.creatives_count,
                unique_advertisers=fb.unique_advertisers,
                momentum_30d=fb.momentum_30d,
                notes=fb.notes + " Режим searchapi_meta: нет AppConfig.",
                data_source="mock",
                fb_pages_count=0,
            )
        sq = _searchapi_meta_ad_signal(brand, app_cfg)
        if sq is not None:
            return _with_tiktok(sq)
        rp = _rapidapi_ad_signal(brand, fb_country, rapidapi_key, use_rapidapi)
        if rp is not None:
            return _with_tiktok(
                AdSpySignal(
                    brand=rp.brand,
                    primary_geo=rp.primary_geo,
                    geos_active=rp.geos_active,
                    creatives_count=rp.creatives_count,
                    unique_advertisers=rp.unique_advertisers,
                    momentum_30d=rp.momentum_30d,
                    notes=rp.notes + " Fallback: SearchAPI.io Meta не вернул объявления или ошибка HTTP.",
                    data_source="rapidapi_facebook_pages",
                    fb_pages_count=rp.fb_pages_count,
                )
            )
        fb = mock_ad_spy(brand)
        return _with_tiktok(
            AdSpySignal(
                brand=fb.brand,
                primary_geo=fb.primary_geo,
                geos_active=fb.geos_active,
                creatives_count=fb.creatives_count,
                unique_advertisers=fb.unique_advertisers,
                momentum_30d=fb.momentum_30d,
                notes=fb.notes + " SearchAPI.io Meta: нет данных и нет RapidAPI fallback.",
                data_source="mock_fallback",
                fb_pages_count=0,
            )
        )

    rp = _rapidapi_ad_signal(brand, fb_country, rapidapi_key, use_rapidapi)
    if rp is not None:
        return rp
    if use_rapidapi and (rapidapi_key or "").strip():
        fb = mock_ad_spy(brand)
        return AdSpySignal(
            brand=fb.brand,
            primary_geo=fb.primary_geo,
            geos_active=fb.geos_active,
            creatives_count=fb.creatives_count,
            unique_advertisers=fb.unique_advertisers,
            momentum_30d=fb.momentum_30d,
            notes=fb.notes + " RapidAPI: пустой ответ или ошибка запроса; показан мок.",
            data_source="mock_fallback",
            fb_pages_count=0,
        )
    fb = mock_ad_spy(brand)
    return AdSpySignal(
        brand=fb.brand,
        primary_geo=fb.primary_geo,
        geos_active=fb.geos_active,
        creatives_count=fb.creatives_count,
        unique_advertisers=fb.unique_advertisers,
        momentum_30d=fb.momentum_30d,
        notes=fb.notes + " Нет ключа RapidAPI (export RAPIDAPI_KEY=...).",
        data_source="mock",
        fb_pages_count=0,
    )


def mock_search_seo(brand: str, primary_geo: str) -> SearchSeoSignal:
    r = _brand_rng(brand, "seo")
    volume = int(800 + r.random() * 120_000)
    kd = int(min(95, max(5, 25 + r.random() * 55)))
    yoy = round((r.random() - 0.35) * 120, 1)
    notes = "Брендовая частотка и KD — условные; в проде — из API ключевых слов."
    return SearchSeoSignal(
        brand=brand,
        primary_geo=primary_geo,
        brand_query_volume=volume,
        keyword_difficulty=kd,
        volume_yoy_pct=yoy,
        notes=notes,
        data_source="mock",
    )


_DATAFORSEO_KW_URL = "https://api.dataforseo.com/v3/keywords_data/google/search_volume/live"

_GEO_TO_LOCATION_CODE: dict[str, int] = {
    "US": 2840, "GB": 2826, "DE": 2276, "FR": 2250, "IT": 2380,
    "ES": 2724, "PL": 2616, "BR": 2076, "MX": 2484, "AR": 2032,
    "CO": 2170, "CL": 2152, "PE": 2604, "PT": 2620, "NL": 2528,
    "BE": 2056, "AT": 2040, "CH": 2756, "SE": 2752, "NO": 2578,
    "DK": 2208, "FI": 2246, "IE": 2372, "CZ": 2203, "RO": 2642,
    "HU": 2348, "GR": 2300, "TR": 2792, "RU": 2643, "UA": 2804,
    "IN": 2356, "PH": 2608, "NG": 2566, "KE": 2404, "ZA": 2710,
    "AU": 2036, "NZ": 2554, "CA": 2124, "JP": 2392, "KR": 2410,
    "SG": 2702, "MY": 2458, "ID": 2360, "TH": 2764, "VN": 2704,
    "EG": 2818, "SA": 2682, "AE": 2784, "BG": 2100, "HR": 2191,
    "RS": 2688,
}


def seo_from_dataforseo(brand: str, geo: str, app_cfg: AppConfig) -> SearchSeoSignal | None:
    """Fetch real keyword search volume from DataForSEO Keywords Data API."""
    login = (app_cfg.dataforseo_login or "").strip()
    pwd = (app_cfg.dataforseo_password or "").strip()
    if not login or not pwd:
        return None

    geo_upper = (geo or "").strip().upper()
    location_code = _GEO_TO_LOCATION_CODE.get(geo_upper)

    task: dict[str, Any] = {"keywords": [brand]}
    if location_code:
        task["location_code"] = location_code

    from dataforseo_trends import _basic_auth_header
    body = json.dumps([task]).encode("utf-8")
    req = urllib.request.Request(
        _DATAFORSEO_KW_URL,
        data=body,
        headers={
            "Authorization": _basic_auth_header(login, pwd),
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception as e:
        print(f"[DataForSEO Keywords] {brand}: error — {e}", flush=True)
        return None

    tasks = data.get("tasks")
    if not isinstance(tasks, list) or not tasks:
        return None
    result = tasks[0].get("result")
    if not isinstance(result, list) or not result:
        return None

    item = result[0]
    volume = item.get("search_volume") or 0
    competition = item.get("competition") or 0.0
    cpc = item.get("cpc") or 0.0

    monthly = item.get("monthly_searches") or []
    yoy = 0.0
    if len(monthly) >= 12:
        recent_3 = sum(m.get("search_volume", 0) or 0 for m in monthly[:3])
        old_3 = sum(m.get("search_volume", 0) or 0 for m in monthly[9:12])
        if old_3 > 0:
            yoy = round((recent_3 - old_3) / old_3 * 100, 1)

    kd = int(min(100, max(0, competition * 100)))

    loc_name = item.get("location_code") or geo_upper
    notes = f"DataForSEO Keywords Data: vol={volume}, competition={competition:.2f}, cpc={cpc:.2f}, geo={loc_name}"
    print(f"[DataForSEO Keywords] {brand}: vol={volume}, kd={kd}, yoy={yoy}%, geo={geo_upper}", flush=True)
    return SearchSeoSignal(
        brand=brand,
        primary_geo=geo_upper or "WW",
        brand_query_volume=volume,
        keyword_difficulty=kd,
        volume_yoy_pct=yoy,
        notes=notes,
        data_source="dataforseo_keywords",
    )


def fetch_seo_signal(brand: str, geo: str, app_cfg: AppConfig | None) -> SearchSeoSignal:
    """Fetch SEO signal: real DataForSEO or neutral fallback (never random mock)."""
    if app_cfg and getattr(app_cfg, "ads_primary_source", "") == "mock":
        return mock_search_seo(brand, geo)

    if app_cfg:
        real = seo_from_dataforseo(brand, geo, app_cfg)
        if real:
            return real

    return SearchSeoSignal(
        brand=brand,
        primary_geo=geo or "WW",
        brand_query_volume=0,
        keyword_difficulty=50,
        volume_yoy_pct=0.0,
        notes="SEO данные недоступны (нет API или бренд не найден). Нейтральные значения.",
        data_source="unavailable",
    )


def mock_trends(brand: str) -> TrendSignal:
    r = _brand_rng(brand, "trend")
    roll = r.random()
    if roll > 0.62:
        sust = "устойчивый"
    elif roll > 0.28:
        sust = "всплеск"
    else:
        sust = "просадка"
    new_geos = r.sample(_GEOS_POOL, k=r.randint(0, 3)) if sust != "просадка" else []
    chg = round((r.random() - 0.4) * 80, 1)
    notes = "90д изменение интереса и новые рынки — мок под Keywordtool/Trends."
    return TrendSignal(
        brand=brand,
        sustainability=sust,
        new_geos_last_90d=sorted(new_geos),
        interest_change_90d_pct=chg,
        notes=notes,
        data_source="mock",
    )


def _trends_geo_resolved(ads_primary_geo: str, config_geo: str) -> str:
    cg = (config_geo or "").strip()
    if cg:
        return cg
    g = (ads_primary_geo or "").strip().upper()
    if len(g) == 2 and g.isalpha():
        return g
    return "Worldwide"


def trend_from_searchapi(brand: str, ads_primary_geo: str, app_cfg: AppConfig) -> TrendSignal | None:
    key = (app_cfg.searchapi_api_key or "").strip()
    if not key:
        return None
    geo = _trends_geo_resolved(ads_primary_geo, app_cfg.searchapi_trends_geo)
    time_rng = app_cfg.searchapi_trends_time
    timeout = app_cfg.searchapi_trends_timeout_sec

    ts = fetch_google_trends_timeseries(
        api_key=key,
        query=brand,
        geo=geo,
        time_range=time_rng,
        timeout_sec=timeout,
    )
    if not ts or isinstance(ts.get("_http_error"), int):
        return None
    series = extract_interest_series(ts, brand)
    if len(series) < 2:
        return None

    n = len(series)
    k = max(1, n // 3)
    early = statistics.mean(series[:k])
    late = statistics.mean(series[-k:])
    if early < 1e-9:
        early = 1e-9
    change_pct = (late - early) / early * 100.0
    mean_all = statistics.mean(series)
    cv = statistics.stdev(series) / mean_all if n > 2 and mean_all > 0 else 0.0

    if change_pct < -18:
        sust = "просадка"
    elif change_pct > 22 or (cv > 0.4 and change_pct > 8):
        sust = "всплеск"
    else:
        sust = "устойчивый"

    new_geos: list[str] = []
    if app_cfg.searchapi_trends_fetch_geo_map:
        gm = fetch_google_trends_geo_map(
            api_key=key,
            query=brand,
            geo="Worldwide",
            time_range=time_rng,
            region=app_cfg.searchapi_trends_region,
            timeout_sec=timeout,
        )
        if gm and not isinstance(gm.get("_http_error"), int):
            new_geos = extract_top_region_geos(gm, brand, limit=5)

    notes = (
        "SearchAPI.io Google Trends (TIMESERIES"
        + ("+GEO_MAP" if app_cfg.searchapi_trends_fetch_geo_map else "")
        + f"), geo={geo}, time={time_rng}. Док: https://www.searchapi.io/docs/google-trends"
    )
    return TrendSignal(
        brand=brand,
        sustainability=sust,
        new_geos_last_90d=new_geos,
        interest_change_90d_pct=round(change_pct, 1),
        notes=notes,
        data_source="searchapi_google_trends",
    )


def trend_from_dataforseo(brand: str, ads_primary_geo: str, app_cfg: AppConfig) -> TrendSignal | None:
    login = (app_cfg.dataforseo_login or "").strip()
    pwd = (app_cfg.dataforseo_password or "").strip()
    if not login or not pwd:
        return None
    geo = _trends_geo_resolved(ads_primary_geo, app_cfg.searchapi_trends_geo)
    time_rng = app_cfg.searchapi_trends_time
    timeout = app_cfg.dataforseo_trends_timeout_sec
    print(f"[DataForSEO Trends] brand={brand}, ads_geo={ads_primary_geo}, cfg_geo={app_cfg.searchapi_trends_geo}, resolved={geo}", flush=True)

    used_geo = geo
    graph_resp = fetch_trends_graph(
        login=login,
        password=pwd,
        query=brand,
        geo=geo,
        time_range=time_rng,
        timeout_sec=timeout,
    )
    if not graph_resp or isinstance(graph_resp.get("_http_error"), int):
        err = graph_resp.get("_http_error") if graph_resp else "None"
        print(f"[DataForSEO Trends] FAIL for {brand} geo={geo}: {err}", flush=True)
        graph_resp = None
    series = extract_graph_series(graph_resp) if graph_resp else []

    if len(series) < 2 and geo and geo.upper() not in ("WORLDWIDE", ""):
        print(f"[DataForSEO Trends] {brand}: {len(series)} pts for geo={geo}, retrying worldwide", flush=True)
        used_geo = "Worldwide"
        graph_resp = fetch_trends_graph(
            login=login, password=pwd, query=brand,
            geo="", time_range=time_rng, timeout_sec=timeout,
        )
        if graph_resp and not isinstance(graph_resp.get("_http_error"), int):
            series = extract_graph_series(graph_resp)

    if len(series) < 2:
        print(f"[DataForSEO Trends] {brand}: only {len(series)} data points → fallback to mock", flush=True)
        return None

    print(f"[DataForSEO Trends] {brand}: OK, {len(series)} pts, geo={used_geo}", flush=True)
    n = len(series)
    k = max(1, n // 3)
    early = statistics.mean(series[:k])
    late = statistics.mean(series[-k:])
    if early < 1e-9:
        early = 1e-9
    change_pct = (late - early) / early * 100.0
    mean_all = statistics.mean(series)
    cv = statistics.stdev(series) / mean_all if n > 2 and mean_all > 0 else 0.0

    if change_pct < -18:
        sust = "просадка"
    elif change_pct > 22 or (cv > 0.4 and change_pct > 8):
        sust = "всплеск"
    else:
        sust = "устойчивый"

    new_geos: list[str] = []
    if app_cfg.searchapi_trends_fetch_geo_map:
        map_resp = fetch_trends_map(
            login=login,
            password=pwd,
            query=brand,
            geo="",
            time_range=time_rng,
            timeout_sec=timeout,
        )
        if map_resp and not isinstance(map_resp.get("_http_error"), int):
            new_geos = extract_map_top_geos(map_resp, limit=5)

    notes = (
        "DataForSEO Google Trends (GRAPH"
        + ("+MAP" if app_cfg.searchapi_trends_fetch_geo_map else "")
        + f"), geo={used_geo}, time_range={time_rng}. "
        f"Док: https://docs.dataforseo.com/v3/keywords_data/google_trends/explore/live/"
    )
    return TrendSignal(
        brand=brand,
        sustainability=sust,
        new_geos_last_90d=new_geos,
        interest_change_90d_pct=round(change_pct, 1),
        notes=notes,
        data_source="dataforseo_google_trends",
    )


def _neutral_trend(brand: str, reason: str) -> TrendSignal:
    """Return neutral trend signal when real data is unavailable."""
    return TrendSignal(
        brand=brand,
        sustainability="стабильно",
        new_geos_last_90d=[],
        interest_change_90d_pct=0.0,
        notes=f"Тренд-данные недоступны ({reason}). Нейтральные значения — не влияет на скор.",
        data_source="unavailable",
    )


def fetch_trend_signal(brand: str, ads_primary_geo: str, app_cfg: AppConfig | None) -> TrendSignal:
    if app_cfg and app_cfg.trends_mode == "dataforseo":
        real = trend_from_dataforseo(brand, ads_primary_geo, app_cfg)
        if real:
            return real
        return _neutral_trend(brand, "DataForSEO: нет данных или бренд неизвестен")
    if app_cfg and app_cfg.trends_mode == "searchapi":
        real = trend_from_searchapi(brand, ads_primary_geo, app_cfg)
        if real:
            return real
        return _neutral_trend(brand, "SearchAPI: нет данных")
    return mock_trends(brand)


def link_profile_to_summary(profile: BrandLinkProfile) -> LinkSignalSummary:
    top = ", ".join(profile.top_donors[:3]) if profile.top_donors else "—"
    return LinkSignalSummary(
        total_anchors=profile.total_anchors,
        unique_donors=profile.unique_donors,
        dr_weighted_sum=profile.weighted_donor_score,
        top_donors_sample=top,
    )


# ─── Нормализация и скоринг (несколько факторов + шум) ──────────────────────


def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def score_ad(signal: AdSpySignal) -> float:
    creatives_n = math.log1p(signal.creatives_count) / math.log1p(500)
    advertisers_n = math.log1p(signal.unique_advertisers) / math.log1p(80)
    mom = {"рост": 1.0, "стабильно": 0.55, "спад": 0.2}[signal.momentum_30d]
    geo_breadth = min(1.0, len(signal.geos_active) / 5)
    base = _clamp01(0.45 * creatives_n + 0.25 * advertisers_n + 0.2 * mom + 0.1 * geo_breadth)
    tt = signal.tiktok_ads_fetched or 0
    if tt > 0:
        tt_n = math.log1p(tt) / math.log1p(150)
        base = _clamp01(base * 0.88 + tt_n * 0.12)
    return base


def score_search(signal: SearchSeoSignal) -> float:
    vol = math.log1p(signal.brand_query_volume) / math.log1p(150_000)
    kd_inv = 1.0 - _clamp01(signal.keyword_difficulty / 100)
    yoy = _clamp01(0.5 + signal.volume_yoy_pct / 200)
    return _clamp01(0.5 * vol + 0.3 * kd_inv + 0.2 * yoy)


def score_trend(signal: TrendSignal) -> float:
    sust = {"устойчивый": 1.0, "стабильно": 0.75, "всплеск": 0.65, "просадка": 0.25}.get(signal.sustainability, 0.5)
    expansion = min(1.0, len(signal.new_geos_last_90d) / 3)
    momentum = _clamp01(0.5 + signal.interest_change_90d_pct / 120)
    return _clamp01(0.55 * sust + 0.25 * expansion + 0.2 * momentum)


def score_links(summary: LinkSignalSummary, donor_count: int) -> float:
    if donor_count <= 0:
        return 0.0
    anchors_n = math.log1p(summary.total_anchors) / math.log1p(200)
    donors_n = math.log1p(summary.unique_donors) / math.log1p(120)
    dr_n = math.log1p(max(0, summary.dr_weighted_sum)) / math.log1p(2500)
    return _clamp01(0.35 * anchors_n + 0.35 * donors_n + 0.3 * dr_n)


def aggregate_verdict(
    brand: str,
    ads: AdSpySignal,
    seo: SearchSeoSignal,
    trend: TrendSignal,
    links: LinkSignalSummary,
    donor_base_size: int,
    weights: dict[str, float] | None = None,
) -> BrandVerdict:
    base_w = weights or {
        "ads": 0.22,
        "search": 0.28,
        "trend": 0.18,
        "links": 0.32,
    }

    sa = score_ad(ads)
    ss = score_search(seo)
    st = score_trend(trend)
    sl = score_links(links, donor_base_size)

    is_mock = {
        "ads": ads.data_source in ("mock", "mock_fallback"),
        "search": getattr(seo, "data_source", "mock") in ("mock", "unavailable"),
        "trend": getattr(trend, "data_source", "mock") in ("mock", "unavailable"),
        "links": False,
    }

    real_w_sum = sum(v for k, v in base_w.items() if not is_mock[k])
    w: dict[str, float] = {}
    for k, bv in base_w.items():
        if is_mock[k]:
            w[k] = 0.0
        elif real_w_sum > 0:
            w[k] = bv / real_w_sum
        else:
            w[k] = bv
    total = 100 * (w["ads"] * sa + w["search"] * ss + w["trend"] * st + w["links"] * sl)

    risk_flags: list[str] = []

    mock_signals = [k for k, v in is_mock.items() if v]
    if mock_signals:
        risk_flags.append(f"нет реальных данных: {', '.join(mock_signals)} (вес этих сигналов = 0)")

    if trend.sustainability == "просадка" and not is_mock["trend"]:
        risk_flags.append("тренд: слабый или падающий интерес")
    if not is_mock["search"] and seo.keyword_difficulty > 78 and seo.brand_query_volume < 5000:
        risk_flags.append("SEO: высокая сложность при умеренном объёме")
    if ads.momentum_30d == "спад" and not is_mock["ads"]:
        risk_flags.append("реклама: заметное снижение активности за 30д")
    if links.total_anchors < 5 and links.unique_donors < 3:
        risk_flags.append("ссылки: мало сигналов по донорской базе")

    if total >= 72:
        tier = "высокая"
        rec = "Кандидат на пилот монобренда: сильная совокупность сигналов."
    elif total >= 48:
        tier = "средняя"
        rec = "Возможен тест / углублённый due diligence по GEO и юридике."
    else:
        tier = "низкая"
        rec = "Пока не приоритет; нужны доп. данные или другой GEO / УТП."

    narrative = _build_narrative_ru(ads, seo, trend, links, tier, risk_flags)
    return BrandVerdict(
        brand=brand,
        primary_geo=ads.primary_geo,
        score=round(total, 1),
        tier=tier,
        recommendation=rec,
        narrative_ru=narrative,
        ad_spy=ads,
        search=seo,
        trend=trend,
        links=links,
        subscores={"ads": round(sa, 3), "search": round(ss, 3), "trend": round(st, 3), "links": round(sl, 3)},
        risk_flags=risk_flags,
    )


def _build_narrative_ru(
    ads: AdSpySignal,
    seo: SearchSeoSignal,
    trend: TrendSignal,
    links: LinkSignalSummary,
    tier: str,
    risks: Sequence[str],
) -> str:
    geos = ", ".join(ads.geos_active[:4])
    new_geo = ", ".join(trend.new_geos_last_90d) if trend.new_geos_last_90d else "без явного расширения"
    if ads.data_source == "rapidapi_facebook_pages":
        ads_lead = (
            f"По данным RapidAPI (поиск страниц Facebook по ключу) найдено {ads.fb_pages_count} страниц; "
            f"основной GEO по аудитории: {ads.primary_geo} (также: {geos}). "
            f"Динамика рекламы за 30д в этом API нет — в скоринге: {ads.momentum_30d}. "
        )
    elif ads.data_source == "searchapi_meta_ad_library":
        ads_lead = (
            f"По данным SearchAPI.io Meta Ad Library: уникальных страниц-рекламодателей ~{ads.fb_pages_count}, "
            f"объявлений в выборке {ads.ads_library_ads_fetched}, уникальных ad_archive_id {ads.ads_library_unique_ad_ids}; "
            f"фильтр country в запросе: {ads.primary_geo}. Динамика (эвристика по start_date, 30д): {ads.momentum_30d}. "
        )
    elif ads.data_source == "apify_meta":
        ads_lead = (
            f"По данным Apify Facebook Ads Scraper: уникальных страниц-рекламодателей ~{ads.fb_pages_count}, "
            f"объявлений в выборке {ads.ads_library_ads_fetched}, уникальных ad_archive_id {ads.ads_library_unique_ad_ids}; "
            f"фильтр country: {ads.primary_geo}. Динамика (эвристика по start_date, 30д): {ads.momentum_30d}. "
        )
    elif ads.data_source == "apify_meta_tiktok":
        ads_lead = (
            f"Apify Facebook Ads Scraper: страниц ~{ads.fb_pages_count}, объявлений {ads.ads_library_ads_fetched}, "
            f"уникальных ad_id {ads.ads_library_unique_ad_ids}, country={ads.primary_geo}, 30д: {ads.momentum_30d}. "
            f"TikTok Ads Library: {ads.tiktok_ads_fetched} объявлений в выборке, ~{ads.tiktok_unique_advertisers} рекламодателей. "
        )
    elif ads.data_source == "searchapi_meta_tiktok":
        ads_lead = (
            f"SearchAPI.io — Meta Ad Library: страниц ~{ads.fb_pages_count}, объявлений {ads.ads_library_ads_fetched}, "
            f"уникальных ad_id {ads.ads_library_unique_ad_ids}, country={ads.primary_geo}, 30д: {ads.momentum_30d}. "
            f"TikTok Ads Library: {ads.tiktok_ads_fetched} объявлений в выборке, ~{ads.tiktok_unique_advertisers} рекламодателей. "
        )
    elif ads.data_source == "rapidapi_facebook_tiktok":
        ads_lead = (
            f"RapidAPI (страницы Facebook по ключу): {ads.fb_pages_count} страниц; Meta Library в этом прогоне недоступна. "
            f"TikTok Ads Library (SearchAPI.io): {ads.tiktok_ads_fetched} объявлений, ~{ads.tiktok_unique_advertisers} рекламодателей; 30д: {ads.momentum_30d}. "
        )
    elif ads.data_source == "searchapi_tiktok_only":
        ads_lead = (
            f"По TikTok Ads Library (SearchAPI.io): {ads.tiktok_ads_fetched} объявлений в выборке, "
            f"~{ads.tiktok_unique_advertisers} рекламодателей; GEO {ads.primary_geo}; динамика 30д: {ads.momentum_30d}. "
            f"Meta Ad Library в этом прогоне не дала устойчивого сигнала. "
        )
    else:
        ads_lead = (
            f"Бренд заметен в рекламе (модель/фолбэк) в GEO {ads.primary_geo} (также: {geos}); "
            f"оценка динамики объявлений за 30д — {ads.momentum_30d}. "
        )
    if trend.data_source in ("searchapi_google_trends", "dataforseo_google_trends"):
        src_label = "DataForSEO" if trend.data_source == "dataforseo_google_trends" else "SearchAPI.io"
        trend_chunk = (
            f"Google Trends ({src_label}): {trend.sustainability} интерес, "
            f"изменение индекса ~{trend.interest_change_90d_pct:+.1f}% (ранний vs поздний отрезок выборки), "
            f"топ-регионы по интересу: {new_geo}. "
        )
    else:
        trend_chunk = (
            f"Тренды: {trend.sustainability} интерес, изменение ~{trend.interest_change_90d_pct:+.1f}% за 90д, "
            f"новые рынки: {new_geo}. "
        )
    base = (
        f"{ads_lead}"
        f"В поиске: объём брендовых запросов ~{seo.brand_query_volume}/мес (условно), "
        f"KD {seo.keyword_difficulty}, год к году {seo.volume_yoy_pct:+.1f}%. "
        f"{trend_chunk}"
        f"По донорам: ~{links.total_anchors} анкорных попаданий, {links.unique_donors} уникальных доноров, "
        f"суммарный DR-score {links.dr_weighted_sum}. "
        f"Итоговая перспективность: {tier}."
    )
    if risks:
        base += " Риски: " + "; ".join(risks) + "."
    return base


# ─── Пайплайн и CSV ─────────────────────────────────────────────────────────


_LINK_COLLECTOR_CACHE: dict[str, RealLinkCollector] = {}


def _get_link_collector(donors_csv: Path, verbose: bool = False) -> RealLinkCollector:
    key = str(donors_csv)
    if key not in _LINK_COLLECTOR_CACHE:
        _LINK_COLLECTOR_CACHE[key] = RealLinkCollector(donors_csv, verbose=verbose)
    return _LINK_COLLECTOR_CACHE[key]


def run_discovery_single(
    brand: str,
    donors_csv: Path,
    *,
    verbose: bool = False,
    fb_country: str = "ALL",
    rapidapi_key: str | None = None,
    use_rapidapi: bool = True,
    app_cfg: AppConfig | None = None,
) -> BrandVerdict:
    """Evaluate a single brand (used for incremental progress reporting)."""
    collector = _get_link_collector(donors_csv, verbose=verbose)
    donor_n = len(collector.donors)
    b = brand.strip()
    ads = fetch_ad_spy_signal(
        b, fb_country=fb_country, rapidapi_key=rapidapi_key,
        use_rapidapi=use_rapidapi, app_cfg=app_cfg,
    )
    seo = fetch_seo_signal(b, ads.primary_geo, app_cfg)
    tr = fetch_trend_signal(b, ads.primary_geo, app_cfg)
    lp = collector.analyze_brand(b)
    lsum = link_profile_to_summary(lp)
    return aggregate_verdict(b, ads, seo, tr, lsum, donor_n)


def run_discovery(
    brands: Iterable[str],
    donors_csv: Path,
    *,
    verbose: bool = False,
    fb_country: str = "ALL",
    rapidapi_key: str | None = None,
    use_rapidapi: bool = True,
    app_cfg: AppConfig | None = None,
) -> list[BrandVerdict]:
    out: list[BrandVerdict] = []
    for brand in brands:
        if not brand.strip():
            continue
        out.append(run_discovery_single(
            brand, donors_csv, verbose=verbose, fb_country=fb_country,
            rapidapi_key=rapidapi_key, use_rapidapi=use_rapidapi, app_cfg=app_cfg,
        ))
    out.sort(key=lambda v: v.score, reverse=True)
    return out


def _verdict_from_dict(d: dict) -> BrandVerdict:
    """Reconstruct BrandVerdict from a serialized dict (asdict output)."""
    ad_raw = d.get("ad_spy") or {}
    se_raw = d.get("search") or {}
    tr_raw = d.get("trend") or {}
    lk_raw = d.get("links") or {}
    return BrandVerdict(
        brand=d.get("brand", ""),
        primary_geo=d.get("primary_geo", ""),
        score=d.get("score", 0),
        tier=d.get("tier", ""),
        recommendation=d.get("recommendation", ""),
        narrative_ru=d.get("narrative_ru", ""),
        ad_spy=AdSpySignal(**{k: v for k, v in ad_raw.items() if k in AdSpySignal.__dataclass_fields__}),
        search=SearchSeoSignal(**{k: v for k, v in se_raw.items() if k in SearchSeoSignal.__dataclass_fields__}),
        trend=TrendSignal(**{k: v for k, v in tr_raw.items() if k in TrendSignal.__dataclass_fields__}),
        links=LinkSignalSummary(**{k: v for k, v in lk_raw.items() if k in LinkSignalSummary.__dataclass_fields__}),
        subscores=d.get("subscores", {}),
        risk_flags=d.get("risk_flags", []),
    )


def export_verdicts_csv(path: Path, verdicts: Sequence[BrandVerdict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "brand",
        "primary_geo",
        "score",
        "tier",
        "recommendation",
        "narrative_ru",
        "ads_geos",
        "ads_creatives",
        "ads_advertisers",
        "ads_momentum_30d",
        "ads_data_source",
        "ads_fb_pages_count",
        "ads_al_pages_found",
        "ads_al_ads_fetched",
        "ads_al_unique_ad_ids",
        "tiktok_ads_fetched",
        "tiktok_unique_advertisers",
        "search_volume",
        "search_kd",
        "search_yoy_pct",
        "trend_sustainability",
        "trend_new_geos",
        "trend_change_90d_pct",
        "trend_data_source",
        "links_anchors",
        "links_unique_donors",
        "links_dr_score",
        "links_top_donors",
        "subscore_ads",
        "subscore_search",
        "subscore_trend",
        "subscore_links",
        "risk_flags",
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for v in verdicts:
            w.writerow(
                {
                    "brand": v.brand,
                    "primary_geo": v.primary_geo,
                    "score": v.score,
                    "tier": v.tier,
                    "recommendation": v.recommendation,
                    "narrative_ru": v.narrative_ru,
                    "ads_geos": ";".join(v.ad_spy.geos_active),
                    "ads_creatives": v.ad_spy.creatives_count,
                    "ads_advertisers": v.ad_spy.unique_advertisers,
                    "ads_momentum_30d": v.ad_spy.momentum_30d,
                    "ads_data_source": v.ad_spy.data_source,
                    "ads_fb_pages_count": v.ad_spy.fb_pages_count,
                    "ads_al_pages_found": v.ad_spy.ads_library_pages_found,
                    "ads_al_ads_fetched": v.ad_spy.ads_library_ads_fetched,
                    "ads_al_unique_ad_ids": v.ad_spy.ads_library_unique_ad_ids,
                    "tiktok_ads_fetched": v.ad_spy.tiktok_ads_fetched,
                    "tiktok_unique_advertisers": v.ad_spy.tiktok_unique_advertisers,
                    "search_volume": v.search.brand_query_volume,
                    "search_kd": v.search.keyword_difficulty,
                    "search_yoy_pct": v.search.volume_yoy_pct,
                    "trend_sustainability": v.trend.sustainability,
                    "trend_new_geos": ";".join(v.trend.new_geos_last_90d),
                    "trend_change_90d_pct": v.trend.interest_change_90d_pct,
                    "trend_data_source": v.trend.data_source,
                    "links_anchors": v.links.total_anchors,
                    "links_unique_donors": v.links.unique_donors,
                    "links_dr_score": v.links.dr_weighted_sum,
                    "links_top_donors": v.links.top_donors_sample,
                    "subscore_ads": v.subscores.get("ads", ""),
                    "subscore_search": v.subscores.get("search", ""),
                    "subscore_trend": v.subscores.get("trend", ""),
                    "subscore_links": v.subscores.get("links", ""),
                    "risk_flags": " | ".join(v.risk_flags),
                }
            )


def _default_brands() -> list[str]:
    return [
        "bet365",
        "Dream11",
        "Betano",
        "KTO",
        "Parimatch",
        "10Cric",
        "STS",
        "LvBet",
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description="Brand Discovery Engine — сводка по брендам и CSV.")
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Путь к config.json (иначе ищется config.json рядом со скриптом).",
    )
    parser.add_argument(
        "--ui",
        action="store_true",
        help="Интерактивное консольное меню вместо одноразового прогона.",
    )
    parser.add_argument(
        "--no-ai-summary",
        action="store_true",
        help="Не генерировать итоговое саммари и не писать файл summary.",
    )
    parser.add_argument(
        "--donors-csv",
        type=Path,
        default=None,
        help="Путь к CSV доноров (по умолчанию из config.json или PRICE LIST.csv).",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Куда сохранить CSV (по умолчанию из config).",
    )
    parser.add_argument(
        "--brands",
        type=str,
        default="",
        help="Список брендов через запятую. Если пусто — config или демо-набор.",
    )
    parser.add_argument(
        "--discover",
        type=int,
        metavar="N",
        default=0,
        help="Взять N случайных кандидатов из мок-выгрузки spy (перекрывает --brands).",
    )
    parser.add_argument(
        "--discover-seed",
        type=int,
        default=None,
        help="Seed для --discover (по умолчанию из config).",
    )
    parser.add_argument(
        "--fb-country",
        type=str,
        default=None,
        help="country для RapidAPI (по умолчанию из config).",
    )
    parser.add_argument(
        "--rapidapi-key",
        type=str,
        default=None,
        help="Ключ RapidAPI (по умолчанию config / RAPIDAPI_KEY).",
    )
    parser.add_argument(
        "--no-rapidapi",
        action="store_true",
        help="Не вызывать RapidAPI, только мок по рекламе.",
    )
    parser.add_argument(
        "--ads-source",
        type=str,
        choices=("rapidapi", "searchapi_meta", "apify_meta", "mock"),
        default=None,
        help="Источник сигнала рекламы (перекрывает data_sources.ads.primary_source в config).",
    )
    parser.add_argument(
        "--trends-source",
        type=str,
        choices=("mock", "searchapi"),
        default=None,
        help="Источник трендов (перекрывает data_sources.trends.mode в config).",
    )
    parser.add_argument("-q", "--quiet", action="store_true", help="Меньше вывода в консоль.")
    args = parser.parse_args()

    cfg = load_merged_config(args.config)
    if args.ads_source:
        cfg.ads_primary_source = args.ads_source
    if args.trends_source:
        cfg.trends_mode = args.trends_source

    if args.ui:
        from console_ui import run_interactive

        run_interactive(args.config)
        return

    donors_csv = args.donors_csv if args.donors_csv is not None else cfg.donors_csv
    out_path = args.out if args.out is not None else cfg.output_csv
    seed = args.discover_seed if args.discover_seed is not None else cfg.discover_seed
    fb_country = (args.fb_country or cfg.fb_country or "ALL").strip() or "ALL"
    r_key = (args.rapidapi_key or "").strip() if args.rapidapi_key else cfg.rapidapi_key
    if not r_key:
        r_key = rapidapi_key_from_env()
    use_rapidapi = False if args.no_rapidapi else cfg.rapidapi_enabled
    quiet = bool(args.quiet or cfg.console_quiet)

    discover_n = args.discover if args.discover > 0 else cfg.discover_random_n
    cli_brands = [x.strip() for x in args.brands.split(",") if x.strip()]

    if discover_n > 0:
        brands = mock_discovered_brands_from_spy(limit=discover_n, seed=seed)
    elif cli_brands:
        brands = cli_brands
    elif cfg.discovery_brands:
        brands = list(cfg.discovery_brands)
    else:
        brands = _default_brands()

    verdicts = run_discovery(
        brands,
        donors_csv,
        verbose=not quiet,
        fb_country=fb_country,
        rapidapi_key=r_key,
        use_rapidapi=use_rapidapi,
        app_cfg=cfg,
    )
    export_verdicts_csv(out_path, verdicts)

    if not quiet:
        print(f"CSV: {out_path.resolve()}")
        print()
        for v in verdicts:
            print(f"【{v.brand}】 {v.score}/100 — {v.tier}")
            print(v.narrative_ru)
            print(f"→ {v.recommendation}")
            print()

    if not args.no_ai_summary:
        from openai_summary import maybe_openai_summary

        summary = maybe_openai_summary(
            verdicts,
            enabled=cfg.openai_enabled,
            api_key=cfg.openai_key,
            model=cfg.openai_model,
            base_url=cfg.openai_base_url,
            system_prompt=cfg.openai_summary_system_prompt,
            timeout_sec=cfg.openai_timeout_sec,
        )
        cfg.summary_output.parent.mkdir(parents=True, exist_ok=True)
        cfg.summary_output.write_text(summary, encoding="utf-8")
        if not quiet:
            src = "OpenAI" if (cfg.openai_enabled and cfg.openai_key.strip()) else "локально"
            print(f"Саммари ({src}): {cfg.summary_output.resolve()}\n")
            print(summary)
            print()


if __name__ == "__main__":
    main()
