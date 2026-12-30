#!/usr/bin/env bash
# Simple DroidLab control: start / stop / restart / status.
#
#   ./droidlab.sh start      # start the web UI (background) + open the browser
#   ./droidlab.sh stop       # stop the web UI
#   ./droidlab.sh restart    # stop then start
#   ./droidlab.sh status     # show UI + emulator state
#
# The emulator itself is started/stopped from the UI (Start/Stop buttons), but:
#   ./droidlab.sh up         # start UI AND launch the default AVD
#   ./droidlab.sh down       # stop the emulator AND the UI
#
# Env: DROIDLAB_PORT (default 8777), DROIDLAB_AVD (default droidlab_root)

set -euo pipefail
cd "$(dirname "$0")"

PORT="${DROIDLAB_PORT:-8777}"
AVD="${DROIDLAB_AVD:-droidlab_root}"
URL="http://127.0.0.1:$PORT"
LOG="/tmp/droidlab-ui.log"

if [ -t 1 ]; then G="\033[32m"; Y="\033[33m"; B="\033[1m"; N="\033[0m"; else G= Y= B= N=; fi
say() { printf "${B}%s${N}\n" "$*"; }

ui_pid() { pgrep -f "dlab ui" || true; }

ui_start() {
  if [ -n "$(ui_pid)" ]; then
    printf "${Y}UI already running${N} (pid $(ui_pid)) -> %s\n" "$URL"; return
  fi
  nohup ./dlab ui --no-open >"$LOG" 2>&1 &
  for _ in $(seq 1 20); do
    curl -s -o /dev/null "$URL/api/env" 2>/dev/null && break; sleep 0.3
  done
  if [ -n "$(ui_pid)" ]; then
    printf "${G}UI started${N} (pid $(ui_pid)) -> %s\n" "$URL"
    command -v open >/dev/null 2>&1 && open "$URL" 2>/dev/null || true
  else
    printf "${Y}UI failed to start${N} — see %s\n" "$LOG"; return 1
  fi
}

ui_stop() {
  if [ -z "$(ui_pid)" ]; then printf "UI not running\n"; return; fi
  pkill -f "dlab ui" && printf "${G}UI stopped${N}\n"
}

emu_serial() { ./dlab devices 2>/dev/null | awk '/emulator-/{print $1; exit}'; }

status() {
  say "DroidLab status"
  local p; p="$(ui_pid)"
  if [ -n "$p" ]; then printf "  UI       ${G}running${N} (pid %s) -> %s\n" "$p" "$URL"
  else printf "  UI       ${Y}stopped${N}\n"; fi
  local s; s="$(emu_serial)"
  if [ -n "$s" ]; then printf "  Emulator ${G}running${N} (%s)\n" "$s"
  else printf "  Emulator ${Y}none running${N}\n"; fi
}

case "${1:-status}" in
  start)   ui_start ;;
  stop)    ui_stop ;;
  restart) ui_stop; sleep 1; ui_start ;;
  status)  status ;;
  up)      ui_start; say "Launching AVD '$AVD'…"; ./dlab launch "$AVD" ;;
  down)    s="$(emu_serial)"; [ -n "$s" ] && ./dlab stop "$s" 2>/dev/null || true; ui_stop ;;
  *) echo "usage: ./droidlab.sh {start|stop|restart|status|up|down}"; exit 1 ;;
esac
