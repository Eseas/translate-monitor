#!/bin/zsh
# Translate Monitor launcher
#   ./run.sh       → 오버레이 데스크톱 앱
#   ./run.sh app   → 브라우저 모드
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  /opt/homebrew/bin/python3.13 -m venv .venv && .venv/bin/pip install -q -r requirements.txt
fi
exec .venv/bin/python "${1:-desktop}.py"
