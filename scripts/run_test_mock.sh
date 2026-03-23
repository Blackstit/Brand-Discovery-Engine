#!/usr/bin/env bash
# Полный прогон без внешних API (мок рекламы и трендов). Нужны только Python 3 и PRICE LIST.csv.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m pip install -r requirements.txt -q
python3 main.py \
  --ads-source mock \
  --trends-source mock \
  --brands bet365 \
  --no-ai-summary \
  --quiet
echo "OK: смотрите brand_discovery_report.csv"
