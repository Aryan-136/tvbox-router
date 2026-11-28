#!/usr/bin/env bash
# Pull-based reconciler for an always-on Linux host that is already in your tailnet.
# Pulls the repo and converges every box in fleet.toml. Safe to run repeatedly.
#
# Install (as a normal user that owns ~/.android/adbkey authorized on the boxes):
#   git clone https://github.com/Aryan-136/tvbox-router.git ~/tvbox-router
#   cp ~/tvbox-router/fleet.example.toml ~/tvbox-router/fleet.toml   # edit it
#   python3 -m venv ~/tvbox-router/.venv && ~/tvbox-router/.venv/bin/pip install -e ~/tvbox-router
#
# systemd (~/.config/systemd/user/tvbox-pull.service):
#   [Service]
#   Type=oneshot
#   ExecStart=%h/tvbox-router/scripts/pull-agent.sh
# and (~/.config/systemd/user/tvbox-pull.timer):
#   [Timer]
#   OnBootSec=2min
#   OnUnitActiveSec=10min
#   [Install]
#   WantedBy=timers.target
# then: systemctl --user enable --now tvbox-pull.timer && loginctl enable-linger "$USER"

set -euo pipefail
REPO="${TVBOX_REPO:-$HOME/tvbox-router}"
cd "$REPO"

before=$(git rev-parse HEAD)
git pull --ff-only --quiet
after=$(git rev-parse HEAD)
if [ "$before" != "$after" ]; then
  echo "updated $before -> $after; reinstalling"
  .venv/bin/pip install --quiet -e .
fi

# Offline boxes are skipped (exit 0); a real failure exits 1 so systemd shows it.
exec .venv/bin/tvbox-router apply --config "${TVBOX_FLEET:-fleet.toml}"
