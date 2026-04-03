# Brand Discovery Engine

Автоматизация поиска и оценки молодых перспективных брендов онлайн-казино по GEO.
Платформа собирает сигналы из рекламы, поиска, трендов и ссылочного профиля, рассчитывает взвешенный скор (0–100) и выдаёт рекомендацию.

---

## Архитектура

```
┌──────────────────────────────────────────────────────────┐
│                   Вход                                   │
│  GEO (страна) → автоматический поиск брендов             │
│  или ручной список брендов                               │
└────────────────────┬─────────────────────────────────────┘
                     │
        ┌────────────┼────────────┬──────────────┐
        ▼            ▼            ▼              ▼
   ┌─────────┐ ┌──────────┐ ┌──────────┐ ┌───────────┐
   │ Реклама │ │   SEO    │ │  Тренды  │ │  Ссылки   │
   │  (22%)  │ │  (28%)   │ │  (18%)   │ │  (32%)    │
   ├─────────┤ ├──────────┤ ├──────────┤ ├───────────┤
   │ Apify   │ │DataForSEO│ │DataForSEO│ │ CSV база  │
   │ Meta Ad │ │ Keywords │ │ Trends   │ │ доноров   │
   │ Library │ │ Data API │ │ Graph+Map│ │           │
   │   +     │ │          │ │          │ │           │
   │SearchAPI│ │          │ │          │ │           │
   │ TikTok  │ │          │ │          │ │           │
   └────┬────┘ └────┬─────┘ └────┬─────┘ └─────┬─────┘
        │           │            │              │
        └───────────┴────────┬───┴──────────────┘
                             ▼
                   ┌──────────────────┐
                   │  Scoring Engine  │
                   │  Нормализация    │
                   │  + взвешенный    │
                   │    агрегат       │
                   └────────┬─────────┘
                            ▼
               ┌────────────────────────┐
               │ Вердикт: 0–100 баллов │
               │ Tier: высокая/средняя/ │
               │        низкая          │
               │ Narrative + risk flags │
               │ CSV-отчёт + саммари    │
               └────────────────────────┘
```

---

## Ключевые возможности

### GEO-дискавери
Ввод страны (ISO-код или название на любом языке) → автоматическая генерация iGaming-запросов → поиск активных рекламодателей через Apify/SearchAPI Meta Ad Library → фильтрация и дедупликация брендов → оценка.

### Мультиисточниковая оценка

| Сигнал | Источник | Что измеряет |
|--------|----------|-------------|
| **Реклама** (22%) | Apify Meta Ad Library, SearchAPI Meta/TikTok | Количество креативов, уникальные рекламодатели, динамика 30д, GEO-охват |
| **SEO** (28%) | DataForSEO Keywords Data API | Поисковый объём бренда, конкуренция, YoY-динамика |
| **Тренды** (18%) | DataForSEO Google Trends (Graph + Map) | Устойчивость интереса, расширение на новые GEO, 90д-изменение |
| **Ссылки** (32%) | Анализ CSV базы доноров | Анкоры, уникальные доноры, DR-взвешенная оценка |

### Умный скоринг
- Если реальные данные для сигнала недоступны, его **вес обнуляется** и перераспределяется между реальными сигналами
- Никаких случайных mock-данных в боевом режиме — только реальные API или нейтральные значения
- Risk-флаги указывают, какие сигналы были недоступны

### Отказоустойчивость
- DataForSEO Trends: если данные по стране пустые → retry Worldwide
- Apify → fallback на SearchAPI для Meta Ads
- Mock-режим для тестирования без трат API-токенов

---

## Источники данных

| Канал | Модуль | API | Конфиг |
|-------|--------|-----|--------|
| Meta Ads Library | `apify_meta_ads.py` | Apify (async workflow) | `apify_token`, `ads.primary_source = apify_meta` |
| Meta Ads Library | `searchapi_meta_ads.py` | SearchAPI.io | `searchapi_api_key`, `ads.primary_source = searchapi_meta` |
| TikTok Ads | `searchapi_tiktok_ads.py` | SearchAPI.io | тот же ключ |
| Facebook Pages | `rapidapi_facebook_pages.py` | RapidAPI | `rapidapi_key` |
| SEO Keywords | `main.py → seo_from_dataforseo()` | DataForSEO Keywords Data | `dataforseo_login`, `dataforseo_password` |
| Google Trends | `dataforseo_trends.py` | DataForSEO Trends Explore | тот же логин/пароль |
| Google Trends | `searchapi_google_trends.py` | SearchAPI.io | `searchapi_api_key`, `trends.mode = searchapi` |
| Доноры/анкоры | `link_collector.py` | Локальный CSV | `paths.donors_csv` |
| AI-саммари | `openai_summary.py` | OpenAI / совместимый | `openai.enabled`, `openai_key` |
| GEO-дискавери | `geo_brand_discovery.py` | Apify или SearchAPI | автоматический выбор |

---

## Установка

```bash
git clone https://github.com/Blackstit/Brand-Discovery-Engine.git
cd Brand-Discovery-Engine
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp config.example.json config.json
cp .env.example .env
# Заполните .env ключами API
```

В корень положите CSV с базой доноров (по умолчанию `PRICE LIST.csv`).

---

## Запуск

```bash
# Интерактивное меню
python3 main.py --ui

# Прогон по брендам из config
python3 main.py

# Явный список брендов
python3 main.py --brands "LV BET,Betclic,STS" --no-ai-summary

# Только mock (без внешних API)
python3 main.py --ads-source mock --trends-source mock --no-ai-summary

# Мок «дискавери»
python3 main.py --discover 8 --no-ai-summary
```

При использовании через веб-платформу (SEO Platform):
- GEO-дискавери: ввод страны → автоматический поиск и оценка
- Режим брендов: ввод списка → оценка каждого
- Mock-режим: тестирование без затрат API-токенов
- Инкрементальный прогресс: результаты появляются по мере анализа

---

## Конфигурация

Копируйте `config.example.json` → `config.json`.

### Основные параметры

| Параметр | Значения | Описание |
|----------|----------|----------|
| `data_sources.ads.primary_source` | `apify_meta`, `searchapi_meta`, `rapidapi`, `mock` | Источник рекламных данных |
| `data_sources.trends.mode` | `dataforseo`, `searchapi`, `mock` | Источник трендов |
| `api_keys.dataforseo_login` | email | Логин DataForSEO |
| `api_keys.dataforseo_password` | string | Пароль DataForSEO |
| `api_keys.apify_token` | string | Токен Apify API |
| `api_keys.searchapi` | string | Ключ SearchAPI.io |
| `discovery.brands` | список | Бренды для оценки |
| `paths.donors_csv` | путь | CSV база доноров |
| `openai.enabled` | bool | Генерация AI-саммари |

Приоритет: переменные окружения / `.env` > `config.json`.

---

## Структура проекта

| Файл | Назначение |
|------|-----------|
| `main.py` | Пайплайн: сигналы → нормализация → скоринг → вердикт → CSV |
| `app_config.py` | Загрузка конфигурации (JSON + env + .env) |
| `geo_brand_discovery.py` | GEO-дискавери: резолвинг стран, генерация запросов, извлечение брендов |
| `dataforseo_trends.py` | DataForSEO Google Trends API (Graph + Map) |
| `apify_meta_ads.py` | Apify Meta Ad Library (async: start → poll → fetch) |
| `searchapi_meta_ads.py` | SearchAPI.io Meta Ad Library |
| `searchapi_tiktok_ads.py` | SearchAPI.io TikTok Ads Library |
| `searchapi_google_trends.py` | SearchAPI.io Google Trends |
| `rapidapi_facebook_pages.py` | RapidAPI поиск Facebook-страниц |
| `link_collector.py` | Анализ ссылочного профиля по базе доноров |
| `openai_summary.py` | AI-саммари по таблице вердиктов |
| `console_ui.py` | Консольное меню |
| `searchapi_client.py` | HTTP-клиент SearchAPI.io |

---

## Скоринг

Базовые веса: реклама **0.22**, SEO **0.28**, тренды **0.18**, ссылки **0.32**.

Если реальные данные по сигналу отсутствуют:
- Сигнал получает **вес 0**
- Его доля перераспределяется между остальными сигналами пропорционально
- В risk_flags указано, какие данные были недоступны

Итог: скор 0–100, уровень **высокая / средняя / низкая**, рекомендация, нарратив на русском.

Детали: функции `score_*` и `aggregate_verdict` в `main.py`.

---

## Пример результата

| Бренд | Скор | Реклама | SEO | Тренды | Tier |
|-------|------|---------|-----|--------|------|
| STS | 88.7 | SearchAPI Meta+TikTok | DataForSEO: 2.2M vol, KD 6 | DataForSEO: +8.2% | Высокая |
| Betclic | 82.3 | SearchAPI Meta+TikTok | DataForSEO: 5M vol, KD 6 | DataForSEO: +30.3% YoY | Высокая |
| LV BET | 70.3 | SearchAPI Meta+TikTok | DataForSEO: 27K vol, KD 23 | DataForSEO: -16.6% | Средняя |

Все данные — реальные API, ни одного mock.

---

## Лицензия

Проприетарный проект. При использовании укажите источник.
