#!/usr/bin/env bash
# Install decision-ledger systemd --user timers:
#   - decision-ledger-record.timer  (every 30min: snapshot BTC + ETH)
#   - decision-ledger-decide.timer  (every 4h: v3 decide BTC + ETH @ haiku)
#
# Usage:
#   bash deploy/systemd/install.sh             # install + enable + start
#   bash deploy/systemd/install.sh status      # show timer state
#   bash deploy/systemd/install.sh uninstall   # stop + disable + unlink
#
# Notes:
#   - Uses `systemctl --user`, so requires `loginctl enable-linger ubuntu`
#     for the timers to keep running after logout.
#   - Service units carry User=ubuntu / Group=ubuntu — silently ignored in
#     user-mode systemd, which is fine (units run as the calling user).
#   - secrets/decision-ledger.env must exist before enabling.

set -euo pipefail

THIS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
UNIT_DIR="$HOME/.config/systemd/user"
UNITS=(
  decision-ledger-record.service
  decision-ledger-record.timer
  decision-ledger-decide.service
  decision-ledger-decide.timer
)
TIMERS=(
  decision-ledger-record.timer
  decision-ledger-decide.timer
)

cmd="${1:-install}"

ensure_linger() {
  if ! loginctl show-user "$USER" 2>/dev/null | grep -q 'Linger=yes'; then
    echo "WARN: linger is not enabled for $USER — timers will stop on logout."
    echo "      Run: sudo loginctl enable-linger $USER"
  fi
}

require_env() {
  local env_file="$THIS_DIR/../../secrets/decision-ledger.env"
  if [[ ! -f "$env_file" ]]; then
    echo "ERROR: $env_file not found — services will fail to start." >&2
    exit 1
  fi
}

case "$cmd" in
  install)
    require_env
    mkdir -p "$UNIT_DIR"
    for u in "${UNITS[@]}"; do
      ln -sf "$THIS_DIR/$u" "$UNIT_DIR/$u"
      echo "linked $u -> $UNIT_DIR/$u"
    done
    systemctl --user daemon-reload
    for t in "${TIMERS[@]}"; do
      systemctl --user enable --now "$t"
      echo "enabled+started $t"
    done
    ensure_linger
    echo
    systemctl --user list-timers --all | grep -E 'decision-ledger|NEXT' || true
    ;;

  status)
    systemctl --user list-timers --all | grep -E 'decision-ledger|NEXT' || true
    echo
    for u in "${UNITS[@]}"; do
      echo "=== $u ==="
      systemctl --user status "$u" --no-pager -n 0 || true
    done
    ;;

  uninstall)
    for t in "${TIMERS[@]}"; do
      systemctl --user disable --now "$t" || true
    done
    for u in "${UNITS[@]}"; do
      rm -f "$UNIT_DIR/$u"
      echo "removed $UNIT_DIR/$u"
    done
    systemctl --user daemon-reload
    ;;

  *)
    echo "usage: $0 [install|status|uninstall]" >&2
    exit 2
    ;;
esac
