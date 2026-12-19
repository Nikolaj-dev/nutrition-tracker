#!/usr/bin/env bash
# One-time server setup: installs the auto-deploy script and enables its timer.
# Run as root from the repository: sudo ./deploy/install.sh
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
install -m 755 "$here/autodeploy.sh" /usr/local/bin/nutrition-autodeploy
install -m 644 "$here/nutrition-autodeploy.service" /etc/systemd/system/
install -m 644 "$here/nutrition-autodeploy.timer" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now nutrition-autodeploy.timer
systemctl list-timers nutrition-autodeploy.timer --no-pager
