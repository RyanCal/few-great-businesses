#!/bin/bash
# Puts the funnel and the watch on this machine's own timers (systemd, user level). Nothing else is installed.
#   ops/install.sh /path/to/config.toml          turn on
#   ops/install.sh --off                         turn off (data stays)
set -euo pipefail
units="$HOME/.config/systemd/user"
names=(few-great-businesses-run few-great-businesses-read few-great-businesses-health few-great-businesses-backup)
if [ "${1:-}" = "--off" ]; then
  for n in "${names[@]}"; do systemctl --user disable --now "$n.timer" 2>/dev/null || true; done
  echo "off. Turn on again: ops/install.sh <config.toml>"; exit 0
fi
config=$(realpath "${1:?give the path of your config.toml}")
code=$(cd "$(dirname "$0")/.." && pwd)
python=$(command -v python3)
"$python" -c 'import sys; sys.exit(sys.version_info < (3, 11))' || { echo "needs Python 3.11 or newer"; exit 1; }
mkdir -p "$units"
unit() { # name, command, when, description, limit
  cat > "$units/$1.service" <<U
[Unit]
Description=$4
[Service]
Type=oneshot
WorkingDirectory=$code
Environment="PATH=$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin"
Environment=PYTHONDONTWRITEBYTECODE=1
ExecStart="$python" -m fewgreat --config "$config" $2
TimeoutStartSec=$5
Nice=10
U
  cat > "$units/$1.timer" <<U
[Unit]
Description=$4
[Timer]
$3
Persistent=true
RandomizedDelaySec=60
[Install]
WantedBy=timers.target
U
}
unit few-great-businesses-run    run    $'OnCalendar=*:0/30' "Few Great Businesses: the market's new reports, prices, rates, messages" 1500
unit few-great-businesses-read   read   $'OnCalendar=*:17' "Few Great Businesses: let a reader work through the queue" 3300
unit few-great-businesses-health health $'OnCalendar=*-*-* 09:20:00\nOnCalendar=*-*-* 17:20:00' "Few Great Businesses: is the program itself alive" 300
unit few-great-businesses-backup backup $'OnCalendar=*-*-* 18:40:00' "Few Great Businesses: daily copies" 600
systemctl --user daemon-reload
for n in "${names[@]}"; do systemctl --user enable --now "$n.timer"; done
systemctl --user list-timers 'few-great-businesses-*' --no-pager
if [ "$(loginctl show-user "$(id -un)" -p Linger --value 2>/dev/null)" = "no" ]; then
  echo "NOTE: these timers stop when you log out. To keep them running: sudo loginctl enable-linger $(id -un)"
fi
echo "on. Turn off: $code/ops/install.sh --off"
