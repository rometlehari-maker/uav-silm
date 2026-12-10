#!/usr/bin/env bash
# Back to the FLIGHT configuration (run on the Pi): official flight firmware,
# the saved flight parameters restored and checked one by one, GPS bridge on.
set -euo pipefail
cd "$(dirname "$0")"
PY="$HOME/silm-venv/bin/python"
SNAP="state/flight-params-latest.param"
[ -f "$SNAP" ] || { echo "no saved flight parameters ($SNAP)"; exit 1; }
FC_DEV="$(ls /dev/serial/by-id/usb-ArduPilot_MatekH743*-if00 2>/dev/null | head -1)"
[ -n "$FC_DEV" ] || { echo "flight controller not found on USB"; exit 1; }

echo "==> 1/3 flashing the official flight firmware"
systemctl --user stop silm-sim-router 2>/dev/null || true
systemctl --user stop silm-router
"$PY" -u "$HOME/onboard/groundstation/vendor/ardupilot_uploader.py" --port \
  "/dev/serial/by-id/usb-ArduPilot_MatekH743*-BL_*-if00,/dev/serial/by-id/usb-ArduPilot_MatekH743-BL_*-if00,$FC_DEV" firmware/arduplane-4.7.3-MatekH743-OFFICIAL-flight.apj \
  2>&1 | tr -cd '[:print:]\r\n' | tr '\r' '\n' | grep -E "Found board|Erase|Verify : \[=+\] 100|Rebooting|ERROR|error" | uniq
sleep 8
systemctl --user start silm-router
sleep 4
"$PY" fc_params.py version | tee state/version-after-sim.txt
grep -q "FLIGHT firmware" state/version-after-sim.txt || { echo "STILL NOT ON FLIGHT FIRMWARE"; exit 1; }

echo "==> 2/3 restoring the flight mission and parameters from $(readlink -f "$SNAP")"
if [ -f state/flight-mission-latest.waypoints ]; then
  "$PY" fc_params.py mission-restore state/flight-mission-latest.waypoints
fi
"$PY" fc_params.py restore "$SNAP"
"$PY" fc_params.py reboot
"$PY" fc_params.py restore "$SNAP"
"$PY" fc_params.py reboot
if ! "$PY" fc_params.py verify "$SNAP"; then
  echo "PARAMETERS DIFFER FROM THE FLIGHT SNAPSHOT - not leaving sim mode; run exit_sim.sh again"
  exit 1
fi
rm -f state/SIM_ACTIVE

echo "==> 3/3 flight GPS bridge back on"
systemctl --user start silm-gps-bridge
systemctl --user is-active silm-router silm-gps-bridge
echo "FLIGHT configuration restored and verified."
