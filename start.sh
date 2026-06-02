#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────
#  SoundRelay — auto-start script
#  Usage:  ./start.sh          (foreground, Ctrl+C to stop)
#          ./start.sh --daemon  (background, writes PID to .soundrelay.pid)
#          ./start.sh --stop    (kill a daemonised instance)
# ─────────────────────────────────────────────────────────────

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PID_FILE="$SCRIPT_DIR/.soundrelay.pid"
LOG_FILE="$SCRIPT_DIR/soundrelay.log"
SERVER="$SCRIPT_DIR/server.py"
PORT="${PORT:-3000}"

GREEN="\033[0;32m"
YELLOW="\033[1;33m"
RED="\033[0;31m"
CYAN="\033[0;36m"
RESET="\033[0m"

# ── helpers ────────────────────────────────────────────────────────────────────

die() { echo -e "${RED}✗ $*${RESET}" >&2; exit 1; }
ok()  { echo -e "${GREEN}✓ $*${RESET}"; }
info(){ echo -e "${CYAN}→ $*${RESET}"; }
warn(){ echo -e "${YELLOW}⚠ $*${RESET}"; }

check_python() {
    local py
    if command -v python3 &>/dev/null; then py=python3
    elif command -v python  &>/dev/null; then py=python
    else die "Python not found. Install Python 3 and try again."; fi

    local ver
    ver=$("$py" -c "import sys; print(sys.version_info.major)")
    [[ "$ver" -ge 3 ]] || die "Python 3 required, found Python $ver."
    echo "$py"
}

ensure_deps() {
    local py="$1"
    info "Checking Python dependencies…"

    # Check inside a venv if one exists
    if [[ -f "$SCRIPT_DIR/.venv/bin/activate" ]]; then
        # shellcheck disable=SC1091
        source "$SCRIPT_DIR/.venv/bin/activate"
        ok "Activated virtual environment (.venv)"
    fi

    local missing=()
    "$py" -c "import flask"       2>/dev/null || missing+=("flask")
    "$py" -c "import flask_socketio" 2>/dev/null || missing+=("flask-socketio")
    "$py" -c "import eventlet; import greenlet" 2>/dev/null || true  # optional but nice

    if [[ ${#missing[@]} -gt 0 ]]; then
        warn "Missing packages: ${missing[*]}"
        info "Installing with pip…"
        "$py" -m pip install "${missing[@]}" --quiet \
            || die "pip install failed. Try: $py -m pip install flask flask-socketio"
        ok "Dependencies installed."
    else
        ok "All dependencies present."
    fi
}

stop_daemon() {
    if [[ ! -f "$PID_FILE" ]]; then
        warn "No PID file found ($PID_FILE). Nothing to stop."; exit 0
    fi
    local pid
    pid=$(cat "$PID_FILE")
    if kill -0 "$pid" 2>/dev/null; then
        kill "$pid"
        rm -f "$PID_FILE"
        ok "SoundRelay (PID $pid) stopped."
    else
        warn "Process $pid not running. Cleaning up stale PID file."
        rm -f "$PID_FILE"
    fi
    exit 0
}

get_lan_ip() {
    # Open a UDP socket toward a public address — no data is sent,
    # but the kernel picks the correct outbound interface IP.
    python3 -c "
import socket
try:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.connect(('8.8.8.8', 80))
    print(s.getsockname()[0])
    s.close()
except Exception:
    print('<your-ip>')
" 2>/dev/null
}

print_urls() {
    local ip
    ip=$(get_lan_ip)
    echo ""
    echo -e "${GREEN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${RESET}"
    echo -e "  🔊  ${GREEN}SoundRelay is running!${RESET}"
    echo -e "${GREEN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${RESET}"
    echo -e "  Localhost  ->  http://localhost:${PORT}"
    echo -e "  Network    ->  ${CYAN}http://${ip}:${PORT}${RESET}"
    echo -e ""
    echo -e "  Pages:"
    echo -e "    /controller.html  — DJ controller  (laptop)"
    echo -e "    /speaker.html     — speaker mode   (phone on same wifi)"
    echo -e "    /local.html       — local player   (this machine)"
    echo -e ""
    echo -e "  Internet:  ${CYAN}ngrok http ${PORT}${RESET}"
    echo -e "${GREEN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${RESET}"
    echo ""
}

# ── argument parsing ───────────────────────────────────────────────────────────

DAEMON=false
for arg in "$@"; do
    case "$arg" in
        --daemon|-d) DAEMON=true ;;
        --stop|-s)   stop_daemon ;;
        --help|-h)
            echo "Usage: $0 [--daemon] [--stop] [PORT=3000]"
            exit 0 ;;
    esac
done

# ── preflight ─────────────────────────────────────────────────────────────────

[[ -f "$SERVER" ]] || die "server.py not found at $SERVER"

PYTHON=$(check_python)
ensure_deps "$PYTHON"

export PORT

# ── launch ────────────────────────────────────────────────────────────────────

if $DAEMON; then
    print_urls
    info "Starting in daemon mode (log → $LOG_FILE) …"
    nohup "$PYTHON" "$SERVER" >"$LOG_FILE" 2>&1 &
    echo $! > "$PID_FILE"
    ok "PID $(cat "$PID_FILE") — to stop: $0 --stop"
else
    print_urls
    info "Starting in foreground (Ctrl+C to stop) …"
    echo ""
    exec "$PYTHON" "$SERVER"
fi
