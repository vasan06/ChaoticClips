#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
if [[ ! -f .venv/Scripts/python.exe && ! -x .venv/bin/python ]]; then
  if command -v py >/dev/null 2>&1; then
    py -3.12 -m venv .venv
  else
    python3.12 -m venv .venv
  fi
fi
python=.venv/Scripts/python.exe
if [[ ! -f "$python" ]]; then
  python=.venv/bin/python
fi
"$python" -m pip install -r ../requirements.txt -r requirements.txt
(
  cd web
  npm ci --no-audit --no-fund
  npm run build
)
cd ..
exec ai_studio/"$python" -m uvicorn app.unified:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
