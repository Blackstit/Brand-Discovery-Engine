#!/usr/bin/env bash
# Нужен SEARCHAPI_API_KEY в окружении или в .env (не коммитить .env).
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m pip install -r requirements.txt -q
if [[ -z "${SEARCHAPI_API_KEY:-}" ]] && [[ -z "${SEARCHAPI_IO_API_KEY:-}" ]]; then
  echo "Задайте SEARCHAPI_API_KEY (например: export SEARCHAPI_API_KEY=... или строка в .env)"
  exit 1
fi
python3 main.py \
  --ads-source searchapi_meta \
  --trends-source searchapi \
  --brands bet365 \
  --no-ai-summary
