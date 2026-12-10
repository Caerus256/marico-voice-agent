#!/usr/bin/env bash
set -euo pipefail
app_dir="$(dirname "$(readlink -f "$0")")"
cd "${TMPDIR:-/tmp}"
export PYTHONPATH="$app_dir${PYTHONPATH:+:$PYTHONPATH}"
port="${PORT:-8000}"

# A venv created in the desktop sandbox may point to a Python unavailable on the host.
if [[ ! -x "$app_dir/.venv/bin/python" ]]; then
  host_python=""
  for candidate in "$app_dir/.venv_indicf5/bin/python" python3.12 python3; do
    if "$candidate" -c 'import sys; raise SystemExit(sys.version_info[:2] != (3, 12))' >/dev/null 2>&1; then
      host_python="$candidate"
      break
    fi
  done
  if [[ -z "$host_python" ]]; then
    printf 'Python 3.12 is required. Set up Python 3.12 and the project virtual environment.\n' >&2
    exit 1
  fi
  for name in python python3 python3.12; do
    if [[ -L "$app_dir/.venv/bin/$name" ]]; then
      rm -- "$app_dir/.venv/bin/$name"
    fi
  done
  "$host_python" -m venv "$app_dir/.venv"
fi

port_busy() {
  "$app_dir/.venv/bin/python" - "$1" <<'PY'
import socket
import sys
with socket.socket() as sock:
    sock.settimeout(0.5)
    sys.exit(0 if sock.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)
PY
}

if port_busy "$port"; then
  health=""
  if command -v curl >/dev/null 2>&1; then
    health="$(curl --silent --fail --max-time 3 "http://127.0.0.1:$port/api/health" || true)"
  fi
  if [[ "$health" == *'"dataset_name"'* && "$health" == *'"status":"ok"'* ]]; then
    printf 'Marico is already running at http://127.0.0.1:%s\n' "$port"
    exit 0
  fi
  if [[ -n "${PORT+x}" ]]; then
    printf 'Port %s is occupied and its Marico health check did not respond. Try another port: PORT=%s ./run.sh\n' "$port" "$((port + 1))" >&2
    exit 1
  fi
  old_port="$port"
  for candidate in {8001..8010}; do
    if ! port_busy "$candidate"; then
      port="$candidate"
      break
    fi
  done
  if port_busy "$port"; then
    printf 'Ports 8000-8010 are occupied. Set PORT to a free port and run ./run.sh again.\n' >&2
    exit 1
  fi
  printf 'Port %s is occupied and not responding; starting Marico on http://127.0.0.1:%s\n' "$old_port" "$port"
fi

exec "$app_dir/.venv/bin/python" -m uvicorn app.main:app --app-dir "$app_dir" --host 127.0.0.1 --port "$port" --reload --reload-dir "$app_dir"
