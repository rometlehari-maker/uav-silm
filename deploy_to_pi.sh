#!/usr/bin/env bash
# =============================================================================
# Copy this folder's software to the aircraft's Pi and restart its programs.
#   ./deploy_to_pi.sh                # Pi reached as "lan" (Ethernet cable)
#   ./deploy_to_pi.sh silm-wifi      # or any ssh host: silm@100.101.206.28 (Tailscale)
#
#   software/    -> ~/onboard       (the flight program, agent, link, tools)
#   simulation/  -> ~/silm-sim-hw   (without ardupilot/ source and the compiler)
# Nothing on the Pi is deleted (downloaded models, settings and flights stay).
# Restarts silm-recon (allowed by the Pi's sudo rules), silm-agent (runs as
# silm; systemd starts it again) and the GPS bridge. Refuses while armed.
# =============================================================================
set -euo pipefail
HOST="${1:-lan}"
HERE="$(cd "$(dirname "$0")" && pwd)"

armed=$(ssh "$HOST" 'curl -s -m 5 localhost:8080/api/status' | python3 -c \
  'import json,sys
try: print(json.load(sys.stdin).get("flying", False))
except Exception: print("unknown")') || armed=unknown
if [ "$armed" = "True" ]; then echo "The aircraft is ARMED or flying: not deploying."; exit 1; fi

echo "==> software -> $HOST:~/onboard"
rsync -a --exclude .venv --exclude __pycache__ --exclude '*.pyc' --exclude pi_software.zip \
  "$HERE/software/" "$HOST:onboard/"
echo "==> simulation -> $HOST:~/silm-sim-hw"
rsync -a --exclude ardupilot --exclude 'gcc-arm-none-eabi-*' --exclude __pycache__ \
  --exclude state --exclude results "$HERE/simulation/" "$HOST:silm-sim-hw/"

echo "==> check and restart"
ssh "$HOST" 'set -e
cd ~/onboard && ~/silm-venv/bin/python run.py --check --config config.yaml | tail -1
sudo -n /usr/bin/systemctl restart silm-recon
pid=$(pgrep -f "silm_recon[.]agent" || true); [ -n "$pid" ] && kill $pid || true
systemctl --user restart silm-gps-bridge
sleep 8
echo "silm-recon: $(systemctl is-active silm-recon)  silm-agent: $(systemctl is-active silm-agent)  gps-bridge: $(systemctl --user is-active silm-gps-bridge)  router: $(systemctl --user is-active silm-router)"'
