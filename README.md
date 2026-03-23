# Brand Discovery Engine

Концепт и частичная автоматизация **комбайна оценки брендов онлайн-казино** для гипотезы монобрендовых сайтов: если бренд заметен в рекламе, растёт интерес в поиске/трендах и его уже тянут конкуренты ссылками — кандидат сильнее.

[Репозиторий](https://github.com/Blackstit/Brand-Discovery-Engine)

---

## Что делает система

1. Для каждого бренда из входного списка собирает **четыре типа сигналов**: реклама (Meta), поиск/SEO (модель), Google Trends, «конкуренты» по базе доноров.
2. **Нормализует** их в структуры данных и считает **взвешенный скор** (0–100).
3. Выдаёт **итог**: уровень перспективности, текстовое объяснение на русском, **CSV** и опционально **саммари** (OpenAI или локальный шаблон).

```mermaid
flowchart LR
  subgraph input [Вход]
    B[Список брендов]
    D[CSV доноров]
  end
  subgraph signals [Сигналы]
    A[Реклама Meta / RapidAPI / мок]
    S[Поиск SEO — мок]
    T[Google Trends — SearchAPI / мок]
    L[Анкоры на донорах — эвристика]
  end
  subgraph out [Выход]
    CSV[brand_discovery_report.csv]
    TXT[summary_ru.txt]
  end
  B --> A & S & T & L
  D --> L
  A & S & T & L --> V[Скоринг и вердикт]
  V --> CSV & TXT
```

---

## Соответствие тестовому заданию

| Требование ТЗ | Реализация |
|---------------|------------|
| Находит бренды из разных источников | **Частично:** основной режим — **заданный список** (`config` / CLI). Есть **мок** «дискавери» (`--discover N`) как задел под выгрузку spy; **живое извлечение имён из рекламы в общий пул** не вынесено в отдельный прод-модуль. |
| Реклама (Meta / spy) | **Да:** [SearchAPI.io Meta Ad Library](https://www.searchapi.io/docs/meta-ad-library-api) и/или **RapidAPI** (поиск страниц Facebook по ключу), либо **мок**. |
| Поиск и SEO | **Мок** (частотка, KD, YoY) — структура под Ahrefs/Semrush заложена в конфиге. |
| Google Trends / Keywordtool | **SearchAPI.io Google Trends** ([док](https://www.searchapi.io/docs/google-trends)): interest over time, карта регионов, эвристика «устойчивый / всплеск / просадка». Keywordtool API не подключался (в ТЗ допускаются моки). |
| Ссылки конкурентов | **Да:** CSV со списком доноров (по умолчанию `PRICE LIST.csv` из ТЗ) — подсчёт анкорных «попаданий» по бренду и агрегаты по донорам. |
| Таблица / CSV + вывод «брать или нет — почему» | **Да:** колонки по каналам, `narrative_ru`, `recommendation`, `risk_flags`. |
| Без тяжёлого UI | **Консоль:** `argparse` + опциональное меню `--ui`. |

Акцент проверки (как в ТЗ): **как разбита задача**, как **склеены источники**, как **решение объясняется** текстом, а не одной цифрой.

---

## Источники данных

| Канал | Реализация | Переменные / конфиг |
|--------|------------|---------------------|
| Meta Ads Library | `searchapi_meta_ads.py` → SearchAPI | `SEARCHAPI_API_KEY`, `data_sources.ads.primary_source = searchapi_meta` |
| Facebook pages (прокси присутствия) | `rapidapi_facebook_pages.py` | `RAPIDAPI_KEY`, `primary_source = rapidapi` |
| Google Trends | `searchapi_google_trends.py` | тот же SearchAPI, `data_sources.trends.mode = searchapi` |
| SEO | мок в `main.py` | `data_sources.search_seo.mode` (задел под API) |
| Доноры и анкоры | `link_collector.py` | `paths.donors_csv` |
| Саммари | `openai_summary.py` | `OPENAI_API_KEY`, `openai.enabled` |

**Секреты:** приоритет **переменные окружения и `.env`** выше, чем поля `api_keys` в `config.json` (файл с ключами в репозиторий не кладём — см. `.gitignore`).

---

## Установка

```bash
git clone https://github.com/Blackstit/Brand-Discovery-Engine.git
cd Brand-Discovery-Engine
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp config.example.json config.json
cp .env.example .env
# Заполните .env при необходимости (или оставьте мок-режимы)
```

В корень положите выгрузку доноров из ТЗ как **`PRICE LIST.csv`** (или укажите путь в `config.json` → `paths.donors_csv`).

---

## Запуск

```bash
# Интерактивное меню
python3 main.py --ui

# Один прогон по брендам из config
python3 main.py

# Явный список брендов, без OpenAI-саммари
python3 main.py --brands bet365,Betano --no-ai-summary

# Только моки (без внешних API)
python3 main.py --ads-source mock --trends-source mock --no-ai-summary

# Мок «дискавери»: N случайных имён из внутреннего пула (демо этапа 1)
python3 main.py --discover 8 --no-ai-summary
```

Скрипты:

- `./scripts/run_test_mock.sh` — быстрый прогон без API.
- `./scripts/run_test_searchapi.sh` — Meta + Trends через SearchAPI (нужен ключ в env).

Артефакты по умолчанию: `brand_discovery_report.csv`, `brand_discovery_summary_ru.txt` (если не передан `--no-ai-summary`).

---

## Конфигурация (`config.json`)

Копируйте из `config.example.json`. Важные узлы:

- `data_sources.ads.primary_source` — `rapidapi` | `searchapi_meta` | `mock`
- `data_sources.trends.mode` — `mock` | `searchapi`
- `data_sources.trends.searchapi` — `time`, `geo`, `fetch_geo_map`, …
- `discovery.brands` — список кандидатов для прогона
- `openai` — опциональное текстовое саммари по таблице вердиктов

Подробности загрузки: `app_config.py` (`load_merged_config`).

---

## Структура репозитория

| Файл | Назначение |
|------|------------|
| `main.py` | Пайплайн, сигналы, скоринг, CSV, CLI |
| `app_config.py` | Слияние JSON + env + `.env` |
| `searchapi_client.py` | Общий HTTP-клиент SearchAPI.io |
| `searchapi_meta_ads.py` | Meta Ad Library |
| `searchapi_google_trends.py` | Google Trends |
| `rapidapi_facebook_pages.py` | RapidAPI Facebook pages |
| `link_collector.py` | Доноры и анкоры |
| `openai_summary.py` | Саммари |
| `console_ui.py` | Консольное меню |
| `config.example.json` | Шаблон настроек |
| `.env.example` | Шаблон секретов |

---

## Скоринг (кратко)

Веса по умолчанию: реклама **0.22**, поиск **0.28**, тренды **0.18**, ссылки **0.32**. Подсчёт нормализованных подбаллов по каналам → итог 0–100, уровень **высокая / средняя / низкая**, флаги рисков и нарратив. Детали — функции `score_*` и `aggregate_verdict` в `main.py`.

---

## Ограничения и честные допущения

- **Дискавери имён** из живой рекламы в виде отдельного конвейера **не реализован**; есть оценка **уже заданных** брендов и мок первого этапа.
- **SEO** — симуляция; готовы слоты под Ahrefs/Semrush.
- **Анкоры** — эвристика по базе доноров, не полный краул бэклинков.

Это сознательно вписывается в формулировку ТЗ: *реальные сервисы, моки или тестовые данные — как удобнее*, с упором на архитектуру и объяснимость.

---

## Лицензия

Учебный / тестовый проект — при использовании укажите источник.
