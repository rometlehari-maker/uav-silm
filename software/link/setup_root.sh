#!/usr/bin/env bash
# =============================================================================
# UAV-SILM: the root-only part of the Pi setup (run ONCE, with sudo)
# =============================================================================
#   sudo bash ~/onboard/link/setup_root.sh            # from an SSH session as silm
#
# Everything that does not need root is already in place and running as the
# silm user (systemd --user + linger): mavlink-routerd, the GPS bridge and an
# unprivileged Tailscale. This script does the rest:
#   1. 4G data: a NetworkManager profile for the SIM7600E-H's RNDIS interface
#      (usb0, the modem dials itself; APN internet.emt.ee is stored in the modem),
#      preferred over Wi-Fi for internet (route metric 50 < Wi-Fi 600).
#      ModemManager is kept away from the modem (it would grab its AT ports).
#   2. eth0: stops the endless DHCP retry on the laptop cable (link-local only),
#      which was dropping the laptop's SSH over Ethernet every ~45 s.
#   3. Tailscale as a system service (kernel networking) that takes over the
#      identity the unprivileged one already has - no second login.
#   4. the SILM onboard software (pi/install.sh: packages, venv, model,
#      silm-recon + silm-agent, hotspot, USB stick), WITHOUT the camera network
#      on eth0 (the laptop uses that cable now; re-run install.sh without
#      --no-camera-net when the SIYI camera is connected).
#
# Safe to run again. Prints what it does. Log: /var/log/silm-setup-root.log
# =============================================================================
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run with sudo: sudo bash $0"; exit 2; }
U="${SUDO_USER:-silm}"
H="$(getent passwd "$U" | cut -d: -f6)"
UID_N="$(id -u "$U")"
ONBOARD="$H/onboard"
exec > >(tee -a /var/log/silm-setup-root.log) 2>&1
say() { printf '\n==> %s\n' "$*"; }
ok() { printf '    ok: %s\n' "$*"; }
as_user() { sudo -u "$U" XDG_RUNTIME_DIR="/run/user/$UID_N" "$@"; }

# ---------------------------------------------------------------- 1. 4G
say "1/4 4G data over the SIM7600E-H (usb0, RNDIS)"
if systemctl list-unit-files ModemManager.service >/dev/null 2>&1 && \
   systemctl list-unit-files ModemManager.service | grep -q ModemManager; then
  systemctl disable --now ModemManager || true
  systemctl mask ModemManager || true
  ok "ModemManager disabled (the GPS bridge and AT tools own the modem's ports)"
fi
if ! nmcli -t -f NAME con show | grep -qx silm-lte; then
  nmcli con add type ethernet ifname usb0 con-name silm-lte autoconnect yes \
    connection.autoconnect-priority 100 ipv4.method auto ipv4.route-metric 50 \
    ipv6.method auto ipv6.route-metric 50 ipv4.dhcp-timeout 60 connection.autoconnect-retries 0
fi
# a modem without data still hands out an address: let NetworkManager's connectivity
# check push such a link behind Wi-Fi (+20000 metric) - see net_fallback_root.sh
bash "$ONBOARD/link/net_fallback_root.sh" >/dev/null 2>&1 && ok "Wi-Fi takes over when 4G has no internet" || true
nmcli con up silm-lte || echo "    (usb0 not up yet - it connects by itself when the modem is ready)"
sleep 3
ip -br addr show usb0 || true
if curl -s --interface usb0 -m 15 -o /dev/null -w '%{http_code}' https://pkgs.tailscale.com/ | grep -q 200; then
  ok "internet over 4G works (usb0)"
else
  echo "    WARNING: no internet over usb0 yet - check: ip addr show usb0; AT+CGPADDR"
fi

# ---------------------------------------------------------------- 2. eth0
say "2/4 Ethernet to the laptop: link-local only (no endless DHCP)"
ETH_CON="$(nmcli -t -f NAME,DEVICE con show | awk -F: '$2=="eth0"{print $1; exit}')"
[ -n "$ETH_CON" ] || ETH_CON="netplan-eth0"
if nmcli -t -f NAME con show | grep -qx "$ETH_CON"; then
  nmcli con modify "$ETH_CON" ipv4.method link-local ipv6.method link-local
  nmcli con up "$ETH_CON" >/dev/null 2>&1 || true
  ok "$ETH_CON: link-local (laptop: ssh lan keeps working)"
fi

# ---------------------------------------------------------------- 3. tailscale
say "3/4 Tailscale as a system service (keeps the identity already approved)"
TS_SRC="$(find "$H/src" -maxdepth 1 -type d -name "tailscale_*_arm64" 2>/dev/null | sort -V | tail -1)"
[ -n "$TS_SRC" ] || { echo "tailscale tarball not found in $H/src"; exit 1; }
install -m 0755 "$TS_SRC/tailscale" /usr/bin/tailscale
install -m 0755 "$TS_SRC/tailscaled" /usr/sbin/tailscaled
install -m 0644 "$TS_SRC/systemd/tailscaled.service" /etc/systemd/system/tailscaled.service
[ -f /etc/default/tailscaled ] || install -m 0644 "$TS_SRC/systemd/tailscaled.defaults" /etc/default/tailscaled
mkdir -p /var/lib/tailscale
USER_STATE="$H/.local/share/tailscale/tailscaled.state"
if [ -f "$USER_STATE" ] && [ ! -f /var/lib/tailscale/tailscaled.state ]; then
  as_user systemctl --user disable --now silm-tailscaled || true
  install -m 0600 "$USER_STATE" /var/lib/tailscale/tailscaled.state
  ok "took over the user Tailscale identity"
fi
as_user systemctl --user disable --now silm-tailscaled 2>/dev/null || true
systemctl daemon-reload
systemctl enable --now tailscaled
sleep 3
tailscale up --hostname=uav-silm --timeout=20s || \
  echo "    -> open the login link above in a browser (once), then: sudo tailscale up --hostname=uav-silm"
tailscale ip -4 || true

# ---------------------------------------------------------------- 4. SILM software
say "4/4 SILM onboard software (pi/install.sh, no camera network on eth0)"
PWFILE="$H/silm-settings/HOTSPOT_PASSWORD.txt"
mkdir -p "$H/silm-settings"; chown "$U:$U" "$H/silm-settings"
if [ ! -s "$PWFILE" ]; then
  tr -dc 'a-km-z2-9' </dev/urandom | head -c 12 >"$PWFILE"; echo >>"$PWFILE"
  chown "$U:$U" "$PWFILE"; chmod 600 "$PWFILE"
fi
# install.sh runs as the user and calls sudo itself
echo "$U ALL=(ALL) NOPASSWD:ALL" >/etc/sudoers.d/zz-silm-setup-tmp; chmod 440 /etc/sudoers.d/zz-silm-setup-tmp
trap 'rm -f /etc/sudoers.d/zz-silm-setup-tmp' EXIT
( cd "$ONBOARD" && sudo -u "$U" -H bash pi/install.sh --no-camera-net --country EE \
    --ssid "SILM-$(hostname)" --password "$(head -1 "$PWFILE")" )
ok "hotspot password saved in $PWFILE"

say "Done."
echo "  4G:        $(ip -4 -br addr show usb0 2>/dev/null || echo 'usb0 not up')"
echo "  Tailscale: $(tailscale ip -4 2>/dev/null || echo 'not logged in')"
echo "  services:  $(as_user systemctl --user is-active silm-router silm-gps-bridge | tr '\n' ' ')"
echo "             $(systemctl is-active silm-recon silm-agent | tr '\n' ' ')"
echo "  Reboot once (sudo reboot) to activate the hotspot, serial port and USB mount."
