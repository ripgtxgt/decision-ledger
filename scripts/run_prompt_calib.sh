#!/usr/bin/env bash
# One-off launcher for prompt_calibration.py that survives harness shell death.
#
# Detachment: setsid + nohup + & + disown — process is reparented to PID 1,
# immune to SIGHUP from the launching shell. PYTHONUNBUFFERED=1 forces
# line-buffered stdout so the log file shows progress in real time.
#
# Outputs (timestamped + "latest" symlink for ease of polling):
#   logs/prompt_calib_<prompt>_n<total>_<ts>.log    stdout + stderr
#   logs/prompt_calib_<prompt>_n<total>_<ts>.pid    one line: $PID
#   logs/prompt_calib_latest.log                    symlink → newest .log
#   logs/prompt_calib_latest.pid                    symlink → newest .pid
#
# Usage:
#   scripts/run_prompt_calib.sh                          # v2 / n_per_symbol=150 / haiku
#   scripts/run_prompt_calib.sh v1 60 claude-haiku-4-5
#   scripts/run_prompt_calib.sh v2 150 claude-haiku-4-5
#
# Verify after launch:
#   kill -0 "$(cat logs/prompt_calib_latest.pid)" && echo alive
#   tail -f logs/prompt_calib_latest.log

set -euo pipefail

PROMPT="${1:-v2}"
N_PER_SYMBOL="${2:-150}"
MODEL="${3:-claude-haiku-4-5}"
DELAY_S="${4:-0.4}"

# decision-ledger project root (script lives in <root>/scripts/)
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

mkdir -p logs

TOTAL=$(( N_PER_SYMBOL * 2 ))  # 2 symbols (BTC + ETH) per current calibration
TS="$(date -u +%Y%m%dT%H%M%SZ)"
TAG="${PROMPT}_n${TOTAL}_${TS}"
LOG="logs/prompt_calib_${TAG}.log"
PIDFILE="logs/prompt_calib_${TAG}.pid"

# Header line so the log shows what was launched even before Python prints anything.
{
  printf '[wrapper] launched_at=%s utc\n' "$TS"
  printf '[wrapper] cmd=python3 scripts/prompt_calibration.py --model %s --prompt %s --n-per-symbol %s --delay-s %s\n' \
         "$MODEL" "$PROMPT" "$N_PER_SYMBOL" "$DELAY_S"
  printf '[wrapper] expected_total_samples=%s (n_per_symbol*2)\n' "$TOTAL"
  printf '[wrapper] cwd=%s\n' "$ROOT"
} > "$LOG"

# setsid: new session, no controlling tty → SIGHUP-immune
# nohup: belt and braces, also ignores SIGHUP
# &: background
# disown -h: remove from shell's job table so shell exit doesn't kill it
# PYTHONUNBUFFERED=1: line-buffered stdout/stderr → log shows progress live
setsid nohup env PYTHONUNBUFFERED=1 \
  python3 scripts/prompt_calibration.py \
    --model "$MODEL" \
    --prompt "$PROMPT" \
    --n-per-symbol "$N_PER_SYMBOL" \
    --delay-s "$DELAY_S" \
  >> "$LOG" 2>&1 &
CHILD_PID=$!
disown -h "$CHILD_PID" 2>/dev/null || true

echo "$CHILD_PID" > "$PIDFILE"

# Refresh "latest" pointers atomically so polling commands don't need timestamps.
ln -sfn "prompt_calib_${TAG}.log" logs/prompt_calib_latest.log
ln -sfn "prompt_calib_${TAG}.pid" logs/prompt_calib_latest.pid

cat <<EOF
[wrapper] launched
  pid:     $CHILD_PID
  log:     $ROOT/$LOG
  pidfile: $ROOT/$PIDFILE
  latest:  $ROOT/logs/prompt_calib_latest.log
verify:  kill -0 $CHILD_PID && echo alive
tail:    tail -f $ROOT/logs/prompt_calib_latest.log
EOF
