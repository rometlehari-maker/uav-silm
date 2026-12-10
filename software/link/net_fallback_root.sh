#!/usr/bin/env bash
# =============================================================================
# UAV-SILM: fall back to Wi-Fi when the 4G modem has no internet (run ONCE, sudo)
#   sudo bash ~/onboard/link/net_fallback_root.sh
#
# The SIM7600E-H in RNDIS mode hands the Pi an address on usb0 even when it has
# no data connection (no SIM, no signal, no credit). usb0's default route
# (metric 50) then wins over Wi-Fi (600) and the Pi has no internet at all - no
# clock sync, no Tailscale. NetworkManager's connectivity check fixes that: a
# device without real internet gets +20000 on its route metric, so Wi-Fi takes
# over until 4G works again (checked every 30 s).
# Also part of setup_root.sh for new installs. Safe to run again.
# =============================================================================
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run with sudo: sudo bash $0"; exit 2; }
cat >/etc/NetworkManager/conf.d/20-silm-connectivity.conf <<'CONF'
# UAV-SILM: deprioritise a link without internet (the 4G modem without data)
[connectivity]
enabled=true
uri=http://nmcheck.gnome.org/check_network_status.txt
response=NetworkManager is online
interval=30
CONF
systemctl reload NetworkManager || systemctl restart NetworkManager
sleep 8
nmcli networking connectivity check || true
ip route show default
echo "usb0 should show metric 20050 while 4G has no internet, 50 when it works."
