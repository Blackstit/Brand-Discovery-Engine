"""
Загрузка настроек из config.json (скопируйте из config.example.json).

Секреты: пустое поле в JSON → подставляется из окружения (приоритет env).

Переменные окружения (ТЗ + расширения), приоритет над api_keys в JSON:
  RAPIDAPI_KEY, RAPIDAPI_KEY_FACEBOOK  — RapidAPI (Facebook pages keyword search)
  SEARCHAPI_API_KEY                    — SearchAPI.io (Meta Ad Library, Google Trends)
  OPENAI_API_KEY                       — саммари
  Опционально: файл .env в корне (python-dotenv), см. .env.example
  AHREFS_API_KEY                       — поиск / SEO / бэклинки (позже)
  SEMRUSH_API_KEY                      — поиск / SEO / бэклинки (позже)
  KEYWORDTOOL_API_KEY                  — Keywordtool.io (тренды/ключи, позже)
  META_ADS_ACCESS_TOKEN                — Meta Marketing API / Ads Library (позже)
  AD_SPY_API_KEY                       — сторонний ad spy (adheart и аналоги, позже)
  SERPAPI_KEY                          — опционально агрегатор SERP
  GOOGLE_CUSTOM_SEARCH_KEY             — Google Programmable Search (опционально)
  GOOGLE_CUSTOM_SEARCH_CX              — идентификатор CSE (cx)
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

from link_collector import default_donors_path

DEFAULT_SUMMARY_SYSTEM_PROMPT = (
    "Ты аналитик iGaming и SEO. Пиши по-русски, кратко и по делу. "
    "Не выдумывай цифры вне переданных данных."
)


def _first_nonempty(*vals: str | None) -> str:
    for v in vals:
        if v is not None and str(v).strip():
            return str(v).strip()
    return ""


def _resolve_path(base_dir: Path, p: str | Path) -> Path:
    pp = Path(p)
    if pp.is_absolute():
        return pp.resolve()
    return (base_dir / pp).resolve()


@dataclass
class AppConfig:
    project_root: Path
    config_path: Path | None

    rapidapi_key: str = ""
    openai_key: str = ""

    ahrefs_api_key: str = ""
    semrush_api_key: str = ""
    keywordtool_api_key: str = ""
    meta_ads_access_token: str = ""
    ad_spy_api_key: str = ""
    serpapi_key: str = ""
    google_custom_search_key: str = ""
    google_custom_search_cx: str = ""
    searchapi_api_key: str = ""
    dataforseo_login: str = ""
    dataforseo_password: str = ""
    apify_token: str = ""

    data_sources: dict[str, Any] = field(default_factory=dict)

    ads_primary_source: str = "rapidapi"
    apify_max_ads: int = 50
    apify_poll_interval: float = 10.0
    apify_max_wait: float = 600.0
    searchapi_meta_country: str = "ALL"
    searchapi_meta_active_status: str = "active"
    searchapi_meta_ad_type: str = "all"
    searchapi_timeout_sec: float = 60.0

    searchapi_tiktok_enabled: bool = True
    searchapi_tiktok_country: str = "ALL"
    searchapi_tiktok_time_period: str = ""
    searchapi_tiktok_sort_by: str = "last_shown_date_newest_to_oldest"
    searchapi_tiktok_timeout_sec: float = 60.0

    trends_mode: str = "mock"
    searchapi_trends_geo: str = ""
    searchapi_trends_time: str = "today 3-m"
    searchapi_trends_region: str = "COUNTRY"
    searchapi_trends_fetch_geo_map: bool = True
    searchapi_trends_timeout_sec: float = 60.0
    dataforseo_trends_timeout_sec: float = 60.0

    rapidapi_enabled: bool = True
    fb_country: str = "ALL"

    openai_enabled: bool = False
    openai_model: str = "gpt-4o-mini"
    openai_base_url: str = "https://api.openai.com/v1"
    openai_timeout_sec: float = 120.0
    openai_summary_system_prompt: str = DEFAULT_SUMMARY_SYSTEM_PROMPT

    donors_csv: Path = field(default_factory=default_donors_path)
    output_csv: Path = field(default_factory=lambda: Path("brand_discovery_report.csv"))
    summary_output: Path = field(default_factory=lambda: Path("brand_discovery_summary_ru.txt"))

    discovery_brands: list[str] = field(default_factory=list)
    discover_random_n: int = 0
    discover_seed: int = 42

    console_quiet: bool = False

    readme_config: str = ""

    def mask_secrets_for_display(self) -> dict[str, Any]:
        def slot(name: str, val: str) -> str:
            return "***" if val else ""

        keys_status = {
            "rapidapi": slot("rapidapi", self.rapidapi_key),
            "openai": slot("openai", self.openai_key),
            "ahrefs": slot("ahrefs", self.ahrefs_api_key),
            "semrush": slot("semrush", self.semrush_api_key),
            "keywordtool": slot("keywordtool", self.keywordtool_api_key),
            "meta_ads_library": slot("meta_ads_library", self.meta_ads_access_token),
            "ad_spy_tool": slot("ad_spy_tool", self.ad_spy_api_key),
            "serpapi": slot("serpapi", self.serpapi_key),
            "google_custom_search_key": slot("gcs_key", self.google_custom_search_key),
            "google_custom_search_cx": slot("gcs_cx", self.google_custom_search_cx),
            "searchapi": slot("searchapi", self.searchapi_api_key),
            "dataforseo": slot("dataforseo", self.dataforseo_login),
            "apify": slot("apify", self.apify_token),
        }
        return {
            "config_path": str(self.config_path) if self.config_path else None,
            "readme_config": self.readme_config[:200] + ("…" if len(self.readme_config) > 200 else ""),
            "api_keys_set": keys_status,
            "data_sources": self.data_sources,
            "ads_primary_source": self.ads_primary_source,
            "searchapi_meta_country": self.searchapi_meta_country,
            "searchapi_meta_active_status": self.searchapi_meta_active_status,
            "searchapi_meta_ad_type": self.searchapi_meta_ad_type,
            "searchapi_tiktok_enabled": self.searchapi_tiktok_enabled,
            "searchapi_tiktok_country": self.searchapi_tiktok_country,
            "searchapi_tiktok_sort_by": self.searchapi_tiktok_sort_by,
            "trends_mode": self.trends_mode,
            "searchapi_trends_geo": self.searchapi_trends_geo or "(из primary_geo или Worldwide)",
            "searchapi_trends_time": self.searchapi_trends_time,
            "rapidapi_enabled": self.rapidapi_enabled,
            "fb_country": self.fb_country,
            "openai_enabled": self.openai_enabled,
            "openai_model": self.openai_model,
            "openai_base_url": self.openai_base_url,
            "donors_csv": str(self.donors_csv),
            "output_csv": str(self.output_csv),
            "summary_output": str(self.summary_output),
            "discovery_brands": self.discovery_brands,
            "discover_random_n": self.discover_random_n,
            "discover_seed": self.discover_seed,
            "console_quiet": self.console_quiet,
        }


def _load_dotenv_if_available(base_dirs: Sequence[Path]) -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    for d in base_dirs:
        p = d / ".env"
        if p.is_file():
            load_dotenv(p, override=False)


def load_merged_config(explicit_config: Path | None = None) -> AppConfig:
    root = Path(__file__).resolve().parent
    _load_dotenv_if_available((root, Path.cwd()))
    candidates: list[Path] = []
    if explicit_config is not None:
        candidates.append(explicit_config)
    candidates.append(root / "config.json")

    config_path: Path | None = None
    raw: dict = {}
    for c in candidates:
        if c.exists() and c.is_file():
            config_path = c.resolve()
            raw = json.loads(config_path.read_text(encoding="utf-8"))
            root = config_path.parent.resolve()
            break

    keys = raw.get("api_keys") or {}
    rp = raw.get("rapidapi") or {}
    oa = raw.get("openai") or {}
    paths = raw.get("paths") or {}
    disc = raw.get("discovery") or {}
    con = raw.get("console") or {}
    data_sources = raw.get("data_sources")
    if not isinstance(data_sources, dict):
        data_sources = {}

    rapidapi_key = _first_nonempty(
        os.environ.get("RAPIDAPI_KEY"),
        os.environ.get("RAPIDAPI_KEY_FACEBOOK"),
        keys.get("rapidapi"),
    )
    openai_key = _first_nonempty(
        os.environ.get("OPENAI_API_KEY"),
        keys.get("openai"),
    )
    ahrefs_api_key = _first_nonempty(
        os.environ.get("AHREFS_API_KEY"),
        keys.get("ahrefs"),
    )
    semrush_api_key = _first_nonempty(
        os.environ.get("SEMRUSH_API_KEY"),
        keys.get("semrush"),
    )
    keywordtool_api_key = _first_nonempty(
        os.environ.get("KEYWORDTOOL_API_KEY"),
        keys.get("keywordtool"),
    )
    meta_ads_access_token = _first_nonempty(
        os.environ.get("META_ADS_ACCESS_TOKEN"),
        os.environ.get("FACEBOOK_ACCESS_TOKEN"),
        keys.get("meta_ads_library"),
    )
    ad_spy_api_key = _first_nonempty(
        os.environ.get("AD_SPY_API_KEY"),
        keys.get("ad_spy_tool"),
    )
    serpapi_key = _first_nonempty(
        os.environ.get("SERPAPI_KEY"),
        keys.get("serpapi"),
    )
    google_custom_search_key = _first_nonempty(
        os.environ.get("GOOGLE_CUSTOM_SEARCH_KEY"),
        keys.get("google_custom_search_key"),
    )
    google_custom_search_cx = _first_nonempty(
        os.environ.get("GOOGLE_CUSTOM_SEARCH_CX"),
        keys.get("google_custom_search_cx"),
    )
    searchapi_api_key = _first_nonempty(
        os.environ.get("SEARCHAPI_API_KEY"),
        os.environ.get("SEARCHAPI_IO_API_KEY"),
        keys.get("searchapi"),
    )
    dataforseo_login = _first_nonempty(
        os.environ.get("DATAFORSEO_LOGIN"),
        keys.get("dataforseo_login"),
    )
    dataforseo_password = _first_nonempty(
        os.environ.get("DATAFORSEO_PASSWORD"),
        keys.get("dataforseo_password"),
    )
    apify_token = _first_nonempty(
        os.environ.get("APIFY_TOKEN"),
        os.environ.get("APIFY_API_TOKEN"),
        keys.get("apify_token"),
    )

    donors_rel = paths.get("donors_csv") or "PRICE LIST.csv"
    out_rel = paths.get("output_csv") or "brand_discovery_report.csv"
    sum_rel = paths.get("summary_output") or "brand_discovery_summary_ru.txt"

    brands = disc.get("brands")
    if not isinstance(brands, list):
        brands = []

    readme = raw.get("readme_config")
    if readme is None:
        readme = ""

    rapidapi_enabled = bool(rp.get("enabled", True))
    ads_cfg = data_sources.get("ads") if isinstance(data_sources, dict) else None
    if not isinstance(ads_cfg, dict):
        ads_cfg = {}
    fb_kw = ads_cfg.get("rapidapi_facebook_keyword_search")
    if isinstance(fb_kw, dict) and "enabled" in fb_kw:
        rapidapi_enabled = bool(fb_kw.get("enabled"))

    ads_primary_source = str(ads_cfg.get("primary_source") or "rapidapi").strip().lower()
    if ads_primary_source not in ("rapidapi", "searchapi_meta", "apify_meta", "mock"):
        ads_primary_source = "rapidapi"

    apify_cfg = ads_cfg.get("apify_meta")
    if not isinstance(apify_cfg, dict):
        apify_cfg = {}
    apify_max_ads = int(apify_cfg.get("max_ads") or 50)
    apify_poll_interval = float(apify_cfg.get("poll_interval") or 10)
    apify_max_wait = float(apify_cfg.get("max_wait") or 600)
    sq_cfg = ads_cfg.get("searchapi_meta")
    if not isinstance(sq_cfg, dict):
        sq_cfg = {}
    searchapi_meta_country = str(sq_cfg.get("country") or "ALL").strip() or "ALL"
    searchapi_meta_active_status = str(sq_cfg.get("active_status") or "active").strip() or "active"
    searchapi_meta_ad_type = str(sq_cfg.get("ad_type") or "all").strip() or "all"
    searchapi_timeout_sec = float(sq_cfg.get("timeout_sec") or 60)

    tt_cfg = ads_cfg.get("searchapi_tiktok")
    if not isinstance(tt_cfg, dict):
        tt_cfg = {}
    searchapi_tiktok_enabled = bool(tt_cfg.get("enabled", True))
    searchapi_tiktok_country = str(tt_cfg.get("country") or "ALL").strip() or "ALL"
    searchapi_tiktok_time_period = str(tt_cfg.get("time_period") or "").strip()
    searchapi_tiktok_sort_by = str(
        tt_cfg.get("sort_by") or "last_shown_date_newest_to_oldest"
    ).strip() or "last_shown_date_newest_to_oldest"
    searchapi_tiktok_timeout_sec = float(tt_cfg.get("timeout_sec") or 60)

    trends_cfg = data_sources.get("trends")
    if not isinstance(trends_cfg, dict):
        trends_cfg = {}
    trends_mode = str(trends_cfg.get("mode") or "mock").strip().lower()
    if trends_mode not in ("mock", "searchapi", "dataforseo"):
        trends_mode = "mock"

    dfs_cfg = trends_cfg.get("dataforseo")
    if not isinstance(dfs_cfg, dict):
        dfs_cfg = {}
    dataforseo_trends_timeout_sec = float(dfs_cfg.get("timeout_sec") or 60)
    sq_tr = trends_cfg.get("searchapi")
    if not isinstance(sq_tr, dict):
        sq_tr = {}
    searchapi_trends_geo = str(sq_tr.get("geo") or "").strip()
    searchapi_trends_time = str(sq_tr.get("time") or "today 3-m").strip() or "today 3-m"
    searchapi_trends_region = str(sq_tr.get("region") or "COUNTRY").strip() or "COUNTRY"
    searchapi_trends_fetch_geo_map = bool(sq_tr.get("fetch_geo_map", True))
    searchapi_trends_timeout_sec = float(sq_tr.get("timeout_sec") or 60)

    return AppConfig(
        project_root=root,
        config_path=config_path,
        rapidapi_key=rapidapi_key,
        openai_key=openai_key,
        ahrefs_api_key=ahrefs_api_key,
        semrush_api_key=semrush_api_key,
        keywordtool_api_key=keywordtool_api_key,
        meta_ads_access_token=meta_ads_access_token,
        ad_spy_api_key=ad_spy_api_key,
        serpapi_key=serpapi_key,
        google_custom_search_key=google_custom_search_key,
        google_custom_search_cx=google_custom_search_cx,
        searchapi_api_key=searchapi_api_key,
        dataforseo_login=dataforseo_login,
        dataforseo_password=dataforseo_password,
        apify_token=apify_token,
        data_sources=dict(data_sources),
        ads_primary_source=ads_primary_source,
        apify_max_ads=apify_max_ads,
        apify_poll_interval=apify_poll_interval,
        apify_max_wait=apify_max_wait,
        searchapi_meta_country=searchapi_meta_country,
        searchapi_meta_active_status=searchapi_meta_active_status,
        searchapi_meta_ad_type=searchapi_meta_ad_type,
        searchapi_timeout_sec=searchapi_timeout_sec,
        searchapi_tiktok_enabled=searchapi_tiktok_enabled,
        searchapi_tiktok_country=searchapi_tiktok_country,
        searchapi_tiktok_time_period=searchapi_tiktok_time_period,
        searchapi_tiktok_sort_by=searchapi_tiktok_sort_by,
        searchapi_tiktok_timeout_sec=searchapi_tiktok_timeout_sec,
        trends_mode=trends_mode,
        searchapi_trends_geo=searchapi_trends_geo,
        searchapi_trends_time=searchapi_trends_time,
        searchapi_trends_region=searchapi_trends_region,
        searchapi_trends_fetch_geo_map=searchapi_trends_fetch_geo_map,
        searchapi_trends_timeout_sec=searchapi_trends_timeout_sec,
        dataforseo_trends_timeout_sec=dataforseo_trends_timeout_sec,
        rapidapi_enabled=rapidapi_enabled,
        fb_country=str(rp.get("fb_country") or "ALL").strip() or "ALL",
        openai_enabled=bool(oa.get("enabled", False)),
        openai_model=str(oa.get("model") or "gpt-4o-mini"),
        openai_base_url=str(oa.get("base_url") or "https://api.openai.com/v1").rstrip("/"),
        openai_timeout_sec=float(oa.get("timeout_sec") or 120),
        openai_summary_system_prompt=str(
            oa.get("summary_system_prompt") or DEFAULT_SUMMARY_SYSTEM_PROMPT
        ),
        donors_csv=_resolve_path(root, donors_rel),
        output_csv=_resolve_path(root, out_rel),
        summary_output=_resolve_path(root, sum_rel),
        discovery_brands=[str(b).strip() for b in brands if str(b).strip()],
        discover_random_n=int(disc.get("discover_random_n") or 0),
        discover_seed=int(disc.get("discover_seed") or 42),
        console_quiet=bool(con.get("quiet", False)),
        readme_config=str(readme),
    )
