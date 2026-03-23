"""
Интерактивное меню для Brand Discovery Engine.
"""

from __future__ import annotations

import sys
from pathlib import Path

from app_config import AppConfig, load_merged_config


def _prompt(msg: str, default: str = "") -> str:
    tail = f" [{default}]" if default else ""
    raw = input(f"{msg}{tail}: ").strip()
    return raw if raw else default


def _pause() -> None:
    input("\nНажмите Enter…")


def run_interactive(config_path: Path | None = None) -> None:
    cfg = load_merged_config(config_path)

    while True:
        print()
        print("=" * 52)
        print("  Brand Discovery Engine — консоль")
        print("=" * 52)
        print(f"  Конфиг: {cfg.config_path or '(нет файла, значения по умолчанию + env)'}")
        print(f"  Доноры CSV: {cfg.donors_csv}")
        print(f"  Выход CSV:  {cfg.output_csv}")
        print(f"  Саммари:    {cfg.summary_output}")
        print("-" * 52)
        print("  1) Запуск: бренды из конфига")
        print("  2) Запуск: ввести бренды вручную (через запятую)")
        print("  3) Запуск: случайные N кандидатов из пула (мок spy)")
        print("  4) Показать настройки (без секретов)")
        print("  5) Перезагрузить config.json с диска")
        print("  0) Выход")
        print("-" * 52)

        choice = _prompt("Выбор", "1")

        if choice == "0":
            print("Выход.")
            sys.exit(0)

        if choice == "5":
            cfg = load_merged_config(config_path)
            print("Конфиг перезагружен.")
            _pause()
            continue

        if choice == "4":
            import json

            print(json.dumps(cfg.mask_secrets_for_display(), ensure_ascii=False, indent=2))
            _pause()
            continue

        if choice in ("1", "2", "3"):
            import main as engine
            from openai_summary import maybe_openai_summary

            brands: list[str] = []
            if choice == "1":
                brands = list(cfg.discovery_brands)
                if not brands:
                    brands = engine._default_brands()
            elif choice == "2":
                raw = _prompt("Бренды", ",".join(cfg.discovery_brands[:4]) if cfg.discovery_brands else "Betano,bet365")
                brands = [b.strip() for b in raw.split(",") if b.strip()]
            else:
                n_s = _prompt("Сколько кандидатов", "8")
                try:
                    n = max(1, int(n_s))
                except ValueError:
                    n = 8
                brands = engine.mock_discovered_brands_from_spy(limit=n, seed=cfg.discover_seed)

            if not brands:
                print("Список брендов пуст.")
                _pause()
                continue

            print(f"\nБренды ({len(brands)}): {', '.join(brands)}\n")

            rapid_key = cfg.rapidapi_key
            use_rp = cfg.rapidapi_enabled
            print(
                f"Реклама: primary_source={cfg.ads_primary_source} "
                f"(searchapi_meta / rapidapi / mock); RapidAPI enabled={use_rp}.\n"
                f"Тренды: mode={cfg.trends_mode} (mock | searchapi — Google Trends через SearchAPI.io)."
            )

            verdicts = engine.run_discovery(
                brands,
                cfg.donors_csv,
                verbose=True,
                fb_country=cfg.fb_country,
                rapidapi_key=rapid_key,
                use_rapidapi=use_rp,
                app_cfg=cfg,
            )
            engine.export_verdicts_csv(cfg.output_csv, verdicts)
            print(f"\nCSV сохранён: {cfg.output_csv.resolve()}\n")

            for v in verdicts:
                print(f"【{v.brand}】 {v.score}/100 — {v.tier}")
                print(v.narrative_ru)
                print(f"→ {v.recommendation}\n")

            do_ai = cfg.openai_enabled and bool(cfg.openai_key.strip())
            if not do_ai:
                print(
                    "(OpenAI саммари выключено в конфиге или нет ключа — "
                    "включите openai.enabled и api_keys.openai или OPENAI_API_KEY.)\n"
                )
            gen = _prompt("Сгенерировать итоговое саммари (OpenAI или локально)? y/N", "y" if do_ai else "n")
            if gen.lower() in ("y", "yes", "д", "да"):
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
                print("\n────────── Саммари ──────────\n")
                print(summary)
                print(f"\nСохранено: {cfg.summary_output.resolve()}")
            _pause()
            continue

        print("Неизвестный пункт.")
        _pause()


if __name__ == "__main__":
    run_interactive(None)
