#!/bin/bash
# Start a read-only recording on the scan computer. Survives Wi-Fi loss and SSH disconnect.
# Usage: drive-log-start.sh [minutes] [flags...]
#   drive-log-start.sh                              unlimited, default pack
#   drive-log-start.sh 30                           30 minutes
#   drive-log-start.sh --pack auto                  pick the data pack from the VIN
#   drive-log-start.sh --ecus 7B0,7C0,7A1 --full    those ECUs, every item every cycle
#   drive-log-start.sh --items "7B0:2101,2104"      just these items
#   drive-log-start.sh --list [flags]               show the plan only (no recording)
# Logs go to $THS_HOME/garage/_incoming/ (THS_HOME defaults to ~/camry); ths-scan adds a line to
# $THS_HOME/garage/<VIN>/journal.md. On the PC, `python -m ths pull` files both under the VIN.
# All flags: ths-scan --help
THS_HOME=${THS_HOME:-~/camry}
BIN=${THS_BIN:-$THS_HOME/ths-scan/target/release/ths-scan}
ARGS=()
if [[ "$1" =~ ^[0-9.]+$ ]]; then ARGS+=(--minutes "$1"); shift; fi
ARGS+=("$@")
for a in "${ARGS[@]}"; do
  if [ "$a" = "--list" ] || [ "$a" = "--help" ]; then "$BIN" log "${ARGS[@]}"; exit 0; fi
done
if pgrep -f "scan log" >/dev/null; then echo "already running (stop with drive-log-stop.sh)"; exit 1; fi
IN="$THS_HOME/garage/_incoming"; mkdir -p "$IN"
LOG="$IN/drive-$(date +%Y%m%d-%H%M%S).log"
CAFF=(); command -v caffeinate >/dev/null && CAFF=(caffeinate -ims)   # macOS: keep awake
THS_HOME="$THS_HOME" THS_LOG="$LOG" nohup "${CAFF[@]}" "$BIN" log "${ARGS[@]}" > "$LOG" 2>&1 </dev/null &
echo "started $LOG (pid $!) args: ${ARGS[*]:-default}"
sleep 2; grep -m2 -E "^T[0-9]+ (VIN|LOG-PLAN pack)" "$LOG"
