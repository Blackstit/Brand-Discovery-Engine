"""
Обнаружение брендов по GEO через Meta Ad Library.

Поток:
  1. Поиск рекламы в Meta Ad Library по iGaming-запросам для указанной страны
  2. Извлечение уникальных pageName из результатов
  3. Нормализация и фильтрация → список кандидатов-брендов

Поддерживает Apify и SearchAPI как бэкенды.
"""

from __future__ import annotations

import re
from typing import Any

_IGAMING_QUERIES = [
    "betting",
    "casino online",
    "sports betting",
    "slots",
    "poker online",
    "sportsbook",
    "apostas",
    "apuestas",
    "wetten",
    "paris sportifs",
    "scommesse",
]

_NOISE_WORDS = {
    "ad library", "facebook", "meta", "instagram", "sponsored",
    "news", "daily", "update", "official", "page", "group",
    "community", "blog", "shop", "store", "market", "app",
}

_GEO_NAMES: dict[str, str] = {
    "россия": "RU", "russia": "RU",
    "италия": "IT", "italy": "IT", "italia": "IT",
    "германия": "DE", "germany": "DE", "deutschland": "DE",
    "франция": "FR", "france": "FR",
    "испания": "ES", "spain": "ES", "españa": "ES",
    "португалия": "PT", "portugal": "PT",
    "бразилия": "BR", "brazil": "BR", "brasil": "BR",
    "мексика": "MX", "mexico": "MX", "méxico": "MX",
    "аргентина": "AR", "argentina": "AR",
    "колумбия": "CO", "colombia": "CO",
    "чили": "CL", "chile": "CL",
    "перу": "PE", "peru": "PE", "perú": "PE",
    "индия": "IN", "india": "IN",
    "польша": "PL", "poland": "PL", "polska": "PL",
    "чехия": "CZ", "czech republic": "CZ", "czechia": "CZ",
    "румыния": "RO", "romania": "RO",
    "болгария": "BG", "bulgaria": "BG",
    "греция": "GR", "greece": "GR",
    "турция": "TR", "turkey": "TR", "türkiye": "TR",
    "нигерия": "NG", "nigeria": "NG",
    "кения": "KE", "kenya": "KE",
    "южная африка": "ZA", "south africa": "ZA",
    "филиппины": "PH", "philippines": "PH",
    "таиланд": "TH", "thailand": "TH",
    "вьетнам": "VN", "vietnam": "VN",
    "индонезия": "ID", "indonesia": "ID",
    "малайзия": "MY", "malaysia": "MY",
    "сингапур": "SG", "singapore": "SG",
    "япония": "JP", "japan": "JP",
    "корея": "KR", "south korea": "KR", "korea": "KR",
    "канада": "CA", "canada": "CA",
    "австралия": "AU", "australia": "AU",
    "великобритания": "GB", "uk": "GB", "united kingdom": "GB", "england": "GB",
    "ирландия": "IE", "ireland": "IE",
    "нидерланды": "NL", "netherlands": "NL",
    "бельгия": "BE", "belgium": "BE",
    "австрия": "AT", "austria": "AT", "österreich": "AT",
    "швейцария": "CH", "switzerland": "CH",
    "швеция": "SE", "sweden": "SE",
    "норвегия": "NO", "norway": "NO",
    "дания": "DK", "denmark": "DK",
    "финляндия": "FI", "finland": "FI",
    "венгрия": "HU", "hungary": "HU",
    "хорватия": "HR", "croatia": "HR",
    "сербия": "RS", "serbia": "RS",
    "украина": "UA", "ukraine": "UA",
    "оаэ": "AE", "uae": "AE", "emirates": "AE",
    "саудовская аравия": "SA", "saudi arabia": "SA",
    "египет": "EG", "egypt": "EG",
    "новая зеландия": "NZ", "new zealand": "NZ",
}

_GEO_QUERY_HINTS: dict[str, list[str]] = {
    "BR": ["apostas", "cassino online", "aposta esportiva"],
    "ES": ["apuestas", "casino online", "apuestas deportivas"],
    "MX": ["apuestas", "casino online", "apuestas deportivas"],
    "AR": ["apuestas", "casino online"],
    "CO": ["apuestas", "casino online"],
    "CL": ["apuestas", "casino online"],
    "PE": ["apuestas", "casino online"],
    "PT": ["apostas", "casino online"],
    "DE": ["wetten", "online casino", "sportwetten"],
    "AT": ["wetten", "online casino", "sportwetten"],
    "FR": ["paris sportifs", "casino en ligne"],
    "IT": ["scommesse", "casino online", "scommesse sportive"],
    "PL": ["zakłady bukmacherskie", "kasyno online"],
    "TR": ["bahis", "casino", "spor bahisleri"],
    "RU": ["ставки", "казино онлайн", "букмекер"],
    "UA": ["ставки", "казино онлайн"],
    "IN": ["betting", "cricket betting", "casino online"],
    "PH": ["betting", "online casino", "sports betting"],
    "NG": ["betting", "sports betting", "casino"],
    "KE": ["betting", "sports betting"],
    "JP": ["ブックメーカー", "オンラインカジノ", "betting"],
}


def resolve_geo(raw: str) -> str:
    """Переводит пользовательский ввод (название страны / ISO) в ISO-2 код."""
    s = raw.strip()
    if not s:
        return ""
    up = s.upper()
    if up in ("ALL", "WW", "WORLDWIDE", "ВСЕ", "МИР"):
        return ""
    if len(s) == 2 and s.isalpha():
        return up
    low = s.lower()
    if low in _GEO_NAMES:
        return _GEO_NAMES[low]
    for name, code in _GEO_NAMES.items():
        if name in low or low in name:
            return code
    if len(s) == 3 and s.isalpha():
        return up[:2]
    return ""


def queries_for_geo(geo: str, extra: list[str] | None = None) -> list[str]:
    """Подбирает iGaming-запросы для поиска рекламы в конкретном GEO."""
    base = list(_GEO_QUERY_HINTS.get(geo.upper(), []))
    seen = {q.lower() for q in base}
    for q in _IGAMING_QUERIES:
        if q.lower() not in seen:
            base.append(q)
            seen.add(q.lower())
    if extra:
        for q in extra:
            if q.strip().lower() not in seen:
                base.append(q.strip())
                seen.add(q.strip().lower())
    return base


def _is_noise_brand(name: str) -> bool:
    low = name.lower()
    if len(low) < 2:
        return True
    if len(low) > 60:
        return True
    for nw in _NOISE_WORDS:
        if low == nw:
            return True
    if re.match(r"^[\d\s\W]+$", name):
        return True
    return False


def extract_brands_from_ads(
    ads: list[dict[str, Any]],
    min_ads: int = 1,
) -> list[dict[str, Any]]:
    """
    Извлекает уникальные бренды из выдачи Meta Ad Library (Apify или SearchAPI).
    Возвращает список {'brand': str, 'page_id': str, 'ads_count': int, 'is_active': bool}.
    """
    brand_map: dict[str, dict[str, Any]] = {}

    for ad in ads:
        if not isinstance(ad, dict):
            continue

        name = ""
        page_id = ""

        snap = ad.get("snapshot")
        if isinstance(snap, dict):
            name = (snap.get("pageName") or snap.get("page_name") or "").strip()
            page_id = str(
                snap.get("pageId") or snap.get("page_id")
                or ad.get("pageID") or ad.get("pageId") or ad.get("page_id") or ""
            )

        if not name:
            name = (ad.get("page_name") or ad.get("pageName") or "").strip()
        if not page_id:
            page_id = str(ad.get("page_id") or ad.get("pageId") or ad.get("pageID") or "")

        if not name:
            continue

        key = name.lower()
        if key not in brand_map:
            brand_map[key] = {
                "brand": name,
                "page_id": page_id,
                "ads_count": 0,
                "active_count": 0,
            }
        brand_map[key]["ads_count"] += 1
        is_active = (
            ad.get("isActive") is True
            or ad.get("is_active") is True
            or str(ad.get("active_status", "")).lower() == "active"
        )
        if is_active:
            brand_map[key]["active_count"] += 1

    results = []
    for info in sorted(brand_map.values(), key=lambda x: x["ads_count"], reverse=True):
        if info["ads_count"] < min_ads:
            continue
        if _is_noise_brand(info["brand"]):
            continue
        results.append({
            "brand": info["brand"],
            "page_id": info["page_id"],
            "ads_count": info["ads_count"],
            "active_count": info["active_count"],
        })

    return results


def discover_brands_searchapi(
    *,
    api_key: str,
    geo: str,
    queries: list[str] | None = None,
    max_per_query: int = 50,
    timeout_sec: float = 60.0,
) -> list[dict[str, Any]]:
    """Обнаружение через SearchAPI.io Meta Ad Library."""
    from searchapi_meta_ads import fetch_meta_ad_library

    if not api_key.strip():
        return []

    qs = queries or queries_for_geo(geo)
    all_ads: list[dict[str, Any]] = []

    for q in qs[:8]:
        print(f"  [searchapi] query={q!r} country={geo} ...", flush=True)
        payload = fetch_meta_ad_library(
            api_key=api_key,
            query=q,
            country=geo,
            active_status="active",
            ad_type="all",
            timeout_sec=timeout_sec,
        )
        if not payload:
            print(f"  [searchapi] {q!r}: None (timeout/error)", flush=True)
            continue
        if payload.get("_http_error"):
            print(f"  [searchapi] {q!r}: HTTP {payload['_http_error']}", flush=True)
            continue
        ads = payload.get("ads")
        if isinstance(ads, list):
            print(f"  [searchapi] {q!r}: {len(ads)} ads", flush=True)
            all_ads.extend(ads[:max_per_query])
        else:
            print(f"  [searchapi] {q!r}: no 'ads' key in response", flush=True)

    brands = extract_brands_from_ads(all_ads)
    print(f"  [searchapi] total: {len(all_ads)} ads → {len(brands)} brands", flush=True)
    return brands


def discover_brands_apify(
    *,
    token: str,
    geo: str,
    queries: list[str] | None = None,
    max_ads: int = 100,
    max_wait: float = 600.0,
    poll_interval: float = 10.0,
) -> list[dict[str, Any]]:
    """Обнаружение через Apify Facebook Ads Scraper."""
    from apify_meta_ads import fetch_meta_ads_apify

    if not token.strip():
        return []

    qs = queries or queries_for_geo(geo)
    all_ads: list[dict[str, Any]] = []

    for q in qs[:3]:
        ads = fetch_meta_ads_apify(
            token=token,
            query=q,
            country=geo,
            active_status="active",
            max_ads=max_ads,
            poll_interval=poll_interval,
            max_wait=max_wait,
        )
        if ads:
            all_ads.extend(ads)

    return extract_brands_from_ads(all_ads)


_MOCK_BRANDS: dict[str, list[str]] = {
    "DE": ["Betano", "LeoVegas", "Tipico", "Wildz", "CrazyBuzzer", "Sunmaker", "Merkur Slots", "Bwin DE"],
    "FR": ["Betclic", "Unibet FR", "Winamax", "ParionsSport", "Bwin FR", "ZEbet", "Betway FR", "PMU"],
    "IT": ["Betway Italia", "StarCasino", "LeoVegas IT", "Snai", "Goldbet", "Lottomatica", "Sisal", "Eurobet"],
    "BR": ["Betano BR", "Rivalo", "Sportingbet", "KTO", "Betmotion", "EstrelaBet", "Betnacional", "Novibet BR"],
    "ES": ["Betway ES", "Codere", "Sportium", "LeoVegas ES", "888sport ES", "Paf", "Marathonbet ES", "Kirolbet"],
    "PL": ["STS", "Fortuna PL", "Betclic PL", "LV BET", "Superbet PL", "Fuksiarz", "Betfan", "Etoto"],
    "DEFAULT": ["BetBoom", "Parimatch", "Vbet", "MelBet", "22bet", "Mostbet", "Betwinner", "1xBet"],
}


def discover_brands_mock(*, geo: str, count: int = 10) -> list[dict[str, Any]]:
    """Return synthetic brand list for testing without API calls."""
    import random
    pool = _MOCK_BRANDS.get(geo.upper(), _MOCK_BRANDS["DEFAULT"])
    rng = random.Random(hash(geo))
    brands = []
    for i, name in enumerate(pool[:count]):
        brands.append({
            "brand": name,
            "page_id": f"mock_{i}",
            "ads_count": rng.randint(3, 30),
            "active_count": rng.randint(1, 20),
        })
    return brands
