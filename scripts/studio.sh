#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="$ROOT/backend"
FRONTEND_DIR="$ROOT/meshy-replica"
VENV="$BACKEND_DIR/.venv-proot"
ENV_FILE="$BACKEND_DIR/.env"

# Runtime state stays outside the repository. /tmp is used when available,
# otherwise the Termux temporary directory (e.g. $TMPDIR or $PREFIX/tmp).
if [ -n "${STUDIO_STATE_DIR:-}" ]; then
  STATE_DIR="$STUDIO_STATE_DIR"
elif [ -d /tmp ] && [ -w /tmp ]; then
  STATE_DIR="/tmp/meshy-studio"
else
  STATE_DIR="${TMPDIR:-${PREFIX:-/data/data/com.termux/files/usr}/tmp}/meshy-studio"
fi

BACKEND_PID_FILE="$STATE_DIR/backend.pid"
FRONTEND_PID_FILE="$STATE_DIR/frontend.pid"
BACKEND_LOG="$STATE_DIR/backend.log"
FRONTEND_LOG="$STATE_DIR/frontend.log"

BACKEND_URL="http://127.0.0.1:8000"
FRONTEND_URL="http://127.0.0.1:5173"

usage() {
  cat <<'EOF'
Usage: scripts/studio.sh <command>

Commands:
  start [sample|tripo]   Start backend (default provider: sample) and Vite dev server
  stop                   Stop backend and frontend, remove PID files
  status                 Show backend and frontend status
EOF
}

ensure_state_dir() {
  umask 077
  mkdir -p "$STATE_DIR"
  chmod 700 "$STATE_DIR" 2>/dev/null || true
}

is_running() {
  local pidfile="$1" pid
  [ -f "$pidfile" ] || return 1
  pid="$(cat "$pidfile" 2>/dev/null || true)"
  [[ "$pid" =~ ^[0-9]+$ ]] || return 1
  kill -0 "$pid" 2>/dev/null
}

read_pid() {
  cat "$1" 2>/dev/null || true
}

http_code() {
  local url="$1"
  curl -sS -m 2 -o /dev/null -w '%{http_code}' "$url" 2>/dev/null || true
}

wait_for_http() {
  local name="$1" url="$2" expected="$3" pidfile="$4" attempts="${5:-60}"
  local code
  for _ in $(seq 1 "$attempts"); do
    if ! is_running "$pidfile"; then
      echo "$name exited during startup. Last log lines ($([ "$name" = Backend ] && echo "$BACKEND_LOG" || echo "$FRONTEND_LOG")):" >&2
      tail -n 20 "$([ "$name" = Backend ] && echo "$BACKEND_LOG" || echo "$FRONTEND_LOG")" >&2 || true
      return 1
    fi
    code="$(http_code "$url")"
    if [ "$code" = "$expected" ]; then
      return 0
    fi
    sleep 0.5
  done
  echo "$name did not become ready at $url (last HTTP code: ${code:-000})." >&2
  return 1
}

start_detached() {
  local pidfile="$1" logfile="$2"
  shift 2
  rm -f "$pidfile"
  if command -v setsid >/dev/null 2>&1; then
    setsid sh -c 'echo $$ > "$1"; shift; exec "$@"' _ "$pidfile" "$@" \
      >"$logfile" 2>&1 < /dev/null &
  else
    nohup sh -c 'echo $$ > "$1"; shift; exec "$@"' _ "$pidfile" "$@" \
      >"$logfile" 2>&1 < /dev/null &
  fi

  for _ in $(seq 1 40); do
    [ -f "$pidfile" ] && return 0
    sleep 0.05
  done
  echo "Could not capture PID for $logfile" >&2
  return 1
}

start_backend() {
  local provider="$1"
  if is_running "$BACKEND_PID_FILE"; then
    echo "Backend: already running (pid $(read_pid "$BACKEND_PID_FILE"))"
    return 0
  fi
  rm -f "$BACKEND_PID_FILE"

  local env_arg=""
  if [ -f "$ENV_FILE" ]; then
    env_arg=" --env-file '$ENV_FILE'"
  fi

  if command -v proot-distro >/dev/null 2>&1; then
    # UPSTREAM_3D_PROVIDER is exported before uvicorn loads --env-file.
    # python-dotenv does not override existing variables, so the requested
    # provider wins while secrets from backend/.env are never echoed.
    start_detached "$BACKEND_PID_FILE" "$BACKEND_LOG" \
      proot-distro login debian -- sh -lc \
      "cd '$ROOT' && exec env UPSTREAM_3D_PROVIDER='$provider' '$VENV/bin/uvicorn' backend.app.main:app --host 127.0.0.1 --port 8000$env_arg"
  else
    local py_args=(backend.app.main:app --host 127.0.0.1 --port 8000)
    if [ -f "$ENV_FILE" ]; then
      py_args+=(--env-file "$ENV_FILE")
    fi
    start_detached "$BACKEND_PID_FILE" "$BACKEND_LOG" \
      env UPSTREAM_3D_PROVIDER="$provider" "$VENV/bin/uvicorn" "${py_args[@]}"
  fi

  wait_for_http Backend "$BACKEND_URL/api/health" 200 "$BACKEND_PID_FILE" 80
  echo "Backend: started (pid $(read_pid "$BACKEND_PID_FILE"), provider=$provider) $BACKEND_URL"
}

start_frontend() {
  if is_running "$FRONTEND_PID_FILE"; then
    echo "Frontend: already running (pid $(read_pid "$FRONTEND_PID_FILE"))"
    return 0
  fi
  rm -f "$FRONTEND_PID_FILE"

  start_detached "$FRONTEND_PID_FILE" "$FRONTEND_LOG" \
    sh -c 'cd "$1" || exit 1; shift; exec "$@"' _ "$FRONTEND_DIR" \
    env VITE_PROVIDER=http \
        VITE_MODEL_PROVIDER=http \
        VITE_API_BASE_URL="$BACKEND_URL" \
        npm run dev -- --host 127.0.0.1 --port 5173

  wait_for_http Frontend "$FRONTEND_URL/" 200 "$FRONTEND_PID_FILE" 80
  echo "Frontend: started (pid $(read_pid "$FRONTEND_PID_FILE")) $FRONTEND_URL"
}

stop_service() {
  local name="$1" pidfile="$2" pid
  if ! is_running "$pidfile"; then
    rm -f "$pidfile"
    echo "$name: not running"
    return 0
  fi

  pid="$(read_pid "$pidfile")"
  echo "Stopping $name (pid $pid)..."
  kill -TERM "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true

  for _ in $(seq 1 50); do
    kill -0 "$pid" 2>/dev/null || break
    sleep 0.1
  done

  if kill -0 "$pid" 2>/dev/null; then
    kill -KILL "-$pid" 2>/dev/null || kill -KILL "$pid" 2>/dev/null || true
  fi
  # Clean up any remaining process in the detached process group.
  kill -KILL "-$pid" 2>/dev/null || true
  rm -f "$pidfile"
  echo "$name: stopped"
}

service_status() {
  local name="$1" pidfile="$2" url="$3" health_path="$4" pid code
  if is_running "$pidfile"; then
    pid="$(read_pid "$pidfile")"
    code="$(http_code "${url}${health_path}")"
    echo "$name: running (pid $pid) $url http=${code:-000}"
    return 0
  fi
  echo "$name: stopped"
  return 1
}

command_start() {
  local provider="${1:-sample}"
  case "$provider" in
    sample|tripo) ;;
    *)
      echo "Unsupported provider: $provider (expected sample or tripo)" >&2
      usage >&2
      exit 2
      ;;
  esac

  [ -x "$VENV/bin/uvicorn" ] || {
    echo "Backend venv not found: $VENV/bin/uvicorn" >&2
    exit 1
  }
  [ -d "$FRONTEND_DIR/node_modules" ] || {
    echo "Frontend dependencies not installed: $FRONTEND_DIR/node_modules" >&2
    exit 1
  }

  ensure_state_dir
  start_backend "$provider"
  start_frontend
  echo "Logs: $STATE_DIR"
}

command_stop() {
  ensure_state_dir
  stop_service Backend "$BACKEND_PID_FILE"
  stop_service Frontend "$FRONTEND_PID_FILE"
}

command_status() {
  local rc=0
  service_status Backend "$BACKEND_PID_FILE" "$BACKEND_URL" "/api/health" || rc=1
  service_status Frontend "$FRONTEND_PID_FILE" "$FRONTEND_URL" "/" || rc=1
  return "$rc"
}

case "${1:-}" in
  start)
    [ $# -le 2 ] || { usage >&2; exit 2; }
    command_start "${2:-sample}"
    ;;
  stop)
    [ $# -eq 1 ] || { usage >&2; exit 2; }
    command_stop
    ;;
  status)
    [ $# -eq 1 ] || { usage >&2; exit 2; }
    command_status
    ;;
  *)
    usage >&2
    exit 2
    ;;
esac
