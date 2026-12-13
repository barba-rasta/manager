#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

PYTHON="$(command -v python3 || true)"
if [[ -z "$PYTHON" ]]; then
    printf 'Error: no se encontró python3. Instala Python 3.10 o posterior y vuelve a ejecutar este instalador.\n' >&2
    exit 1
fi
if ! "$PYTHON" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)'; then
    printf 'Error: se requiere Python 3.10 o posterior.\n' >&2
    exit 1
fi

"$PYTHON" -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
mkdir -p "$HOME/.local/share/manager"
chmod 700 "$HOME/.local/share/manager"

if [[ ! -f .env ]]; then
    API_TOKEN="$(.venv/bin/python -c 'import secrets; print(secrets.token_urlsafe(32))')"
    umask 077
    cat > .env <<EOF
MANAGER_DATA_DIR="$HOME/.local/share/manager"
MANAGER_API_TOKEN="$API_TOKEN"
MANAGER_API_HOST=127.0.0.1
MANAGER_API_PORT=2000
TELEGRAM_TOKEN=
MANAGER_ADMIN_ID=
EOF
    chmod 600 .env
    printf 'Se creó .env con un token API aleatorio; el token no se muestra en pantalla.\n'
else
    printf '.env ya existe; se conservó sin cambios.\n'
fi

printf '\nInstalación lista.\n'
printf 'Menú:        %s/manager.sh\n' "$SCRIPT_DIR"
printf 'API local:   %s/.venv/bin/python %s/server_api.py\n' "$SCRIPT_DIR" "$SCRIPT_DIR"
printf 'Bot opcional: configura TELEGRAM_TOKEN y MANAGER_ADMIN_ID en .env, luego ejecuta %s/.venv/bin/python %s/bot.py\n' "$SCRIPT_DIR" "$SCRIPT_DIR"
printf 'No publiques .env ni la carpeta de datos.\n'
