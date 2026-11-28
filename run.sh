#!/usr/bin/env bash
# GlacierWatch Хоргос — запуск веб-платформы одной командой на macOS / Linux:
#   bash run.sh
# Открыть: http://127.0.0.1:8000
#
# При первом запуске скрипт создаёт .venv, ставит пакеты из requirements-web.txt и собирает фронтенд (3–5 мин).
# Данные: переменная GW_DATA, иначе ./data/web (архив glacierwatch_web_data.zip из Releases распаковать в ./data).
# Порт можно сменить: GW_PORT=8080 bash run.sh
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORT="${GW_PORT:-8000}"

# --- данные ---
if [ -z "${GW_DATA:-}" ]; then
    GW_DATA="$ROOT/data/web"
    # частая ошибка: Finder распаковал архив в data/glacierwatch_web_data/web
    if [ ! -f "$GW_DATA/glacierwatch.sqlite" ] && [ -f "$ROOT/data/glacierwatch_web_data/web/glacierwatch.sqlite" ]; then
        GW_DATA="$ROOT/data/glacierwatch_web_data/web"
    fi
fi
if [ ! -f "$GW_DATA/glacierwatch.sqlite" ]; then
    echo "Не найдены данные ($GW_DATA/glacierwatch.sqlite)."
    echo "Скачайте glacierwatch_web_data.zip из Releases и выполните:"
    echo "  mkdir -p \"$ROOT/data\" && unzip ~/Downloads/glacierwatch_web_data.zip -d \"$ROOT/data\""
    exit 1
fi
export GW_DATA
echo "Данные: $GW_DATA"

# --- Python ---
venv_py() {
    if [ -x "$ROOT/.venv/bin/python" ]; then echo "$ROOT/.venv/bin/python"
    elif [ -x "$ROOT/.venv/Scripts/python.exe" ]; then echo "$ROOT/.venv/Scripts/python.exe"   # Git Bash в Windows
    fi
}
PY="$(venv_py)"
if [ -z "$PY" ]; then
    BASE=""
    for c in python3.12 python3.11 python3 python; do
        if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
            BASE="$c"; break
        fi
    done
    if [ -z "$BASE" ]; then
        echo "Нужен Python 3.11 или 3.12. macOS: brew install python@3.11 (или установщик с python.org)."
        exit 1
    fi
    echo "Создаю окружение Python (.venv) на $("$BASE" --version) и ставлю зависимости..."
    "$BASE" -m venv "$ROOT/.venv"
    PY="$(venv_py)"
    "$PY" -m pip install --upgrade pip
    "$PY" -m pip install -r "$ROOT/requirements-web.txt"
fi

# --- фронтенд ---
if [ ! -f "$ROOT/frontend/dist/index.html" ]; then
    if ! command -v npm >/dev/null 2>&1; then
        echo "Нужен Node.js 20+ (npm). macOS: brew install node (или установщик с nodejs.org)."
        exit 1
    fi
    echo "Сборка фронтенда..."
    (cd "$ROOT/frontend" && { [ -d node_modules ] || npm ci || npm install; } && npm run build)
fi

cd "$ROOT/backend"
echo "GlacierWatch: http://127.0.0.1:$PORT  (остановить: Ctrl+C)"
exec "$PY" -m uvicorn app:app --host 127.0.0.1 --port "$PORT"
