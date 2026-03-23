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
import math
import random
import statistics
from dataclasses import dataclass, field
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
    data_source: str = "mock"  # mock | rapidapi_facebook_pages | mock_fallback | searchapi_meta_ad_library
    fb_pages_count: int = 0
    ads_library_pages_found: int = 0
    ads_library_ads_fetched: int = 0
    ads_library_unique_ad_ids: int = 0


@dataclass
class SearchSeoSignal:
    """Симуляция брендового спроса (Ahrefs / Semrush)."""

    brand: str
    primary_geo: str
    brand_query_volume: int
    keyword_difficulty: int
    volume_yoy_pct: float
    notes: str = ""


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
    if src not in ("rapidapi", "searchapi_meta", "mock"):
        src = "rapidapi"

    if src == "mock":
        return mock_ad_spy(brand)

    if src == "searchapi_meta":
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
            return sq
        rp = _rapidapi_ad_signal(brand, fb_country, rapidapi_key, use_rapidapi)
        if rp is not None:
            return AdSpySignal(
                brand=rp.brand,
                primary_geo=rp.primary_geo,
                geos_active=rp.geos_active,
                creatives_count=rp.creatives_count,
                unique_advertisers=rp.unique_advertisers,
                momentum_30d=rp.momentum_30d,
                notes=rp.notes + " Fallback: SearchAPI.io не вернул объявления или ошибка HTTP.",
                data_source="rapidapi_facebook_pages",
                fb_pages_count=rp.fb_pages_count,
            )
        fb = mock_ad_spy(brand)
        return AdSpySignal(
            brand=fb.brand,
            primary_geo=fb.primary_geo,
            geos_active=fb.geos_active,
            creatives_count=fb.creatives_count,
            unique_advertisers=fb.unique_advertisers,
            momentum_30d=fb.momentum_30d,
            notes=fb.notes + " SearchAPI.io: нет данных и нет RapidAPI fallback.",
            data_source="mock_fallback",
            fb_pages_count=0,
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


def fetch_trend_signal(brand: str, ads_primary_geo: str, app_cfg: AppConfig | None) -> TrendSignal:
    if app_cfg and app_cfg.trends_mode == "searchapi":
        real = trend_from_searchapi(brand, ads_primary_geo, app_cfg)
        if real:
            return real
        fb = mock_trends(brand)
        return TrendSignal(
            brand=fb.brand,
            sustainability=fb.sustainability,
            new_geos_last_90d=fb.new_geos_last_90d,
            interest_change_90d_pct=fb.interest_change_90d_pct,
            notes=fb.notes + " Фолбэк: SearchAPI Trends недоступен или пустой ответ.",
            data_source="mock",
        )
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
    return _clamp01(0.45 * creatives_n + 0.25 * advertisers_n + 0.2 * mom + 0.1 * geo_breadth)


def score_search(signal: SearchSeoSignal) -> float:
    vol = math.log1p(signal.brand_query_volume) / math.log1p(150_000)
    kd_inv = 1.0 - _clamp01(signal.keyword_difficulty / 100)
    yoy = _clamp01(0.5 + signal.volume_yoy_pct / 200)
    return _clamp01(0.5 * vol + 0.3 * kd_inv + 0.2 * yoy)


def score_trend(signal: TrendSignal) -> float:
    sust = {"устойчивый": 1.0, "всплеск": 0.65, "просадка": 0.25}[signal.sustainability]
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
    w = weights or {
        "ads": 0.22,
        "search": 0.28,
        "trend": 0.18,
        "links": 0.32,
    }
    sa = score_ad(ads)
    ss = score_search(seo)
    st = score_trend(trend)
    sl = score_links(links, donor_base_size)
    total = 100 * (w["ads"] * sa + w["search"] * ss + w["trend"] * st + w["links"] * sl)

    risk_flags: list[str] = []
    if trend.sustainability == "просадка":
        risk_flags.append("тренд: слабый или падающий интерес")
    if seo.keyword_difficulty > 78 and seo.brand_query_volume < 5000:
        risk_flags.append("SEO: высокая сложность при умеренном объёме")
    if ads.momentum_30d == "спад":
        risk_flags.append("реклама: заметное снижение активности за 30д")
    if links.total_anchors < 5 and links.unique_donors < 3:
        risk_flags.append("ссылки: мало сигналов по донорской базе (или слабый MOCK)")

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
    else:
        ads_lead = (
            f"Бренд заметен в рекламе (модель/фолбэк) в GEO {ads.primary_geo} (также: {geos}); "
            f"оценка динамики объявлений за 30д — {ads.momentum_30d}. "
        )
    if trend.data_source == "searchapi_google_trends":
        trend_chunk = (
            f"Google Trends (SearchAPI.io): {trend.sustainability} интерес, "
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
    collector = RealLinkCollector(donors_csv, verbose=verbose)
    donor_n = len(collector.donors)
    out: list[BrandVerdict] = []
    for brand in brands:
        b = brand.strip()
        if not b:
            continue
        ads = fetch_ad_spy_signal(
            b,
            fb_country=fb_country,
            rapidapi_key=rapidapi_key,
            use_rapidapi=use_rapidapi,
            app_cfg=app_cfg,
        )
        seo = mock_search_seo(b, ads.primary_geo)
        tr = fetch_trend_signal(b, ads.primary_geo, app_cfg)
        lp = collector.analyze_brand(b)
        lsum = link_profile_to_summary(lp)
        out.append(
            aggregate_verdict(b, ads, seo, tr, lsum, donor_n),
        )
    out.sort(key=lambda v: v.score, reverse=True)
    return out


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
        choices=("rapidapi", "searchapi_meta", "mock"),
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
