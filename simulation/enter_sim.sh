#!/usr/bin/env bash
# Put the REAL flight controller into SIMULATION-ON-HARDWARE mode (run on the Pi).
#   1. saves every flight parameter (state/flight-params-latest.param)
#   2. pauses the flight GPS bridge (the simulator has its own GPS)
#   3. flashes the separate sim firmware, applies sim_overlay.parm
# Undo with exit_sim.sh (flight firmware back + parameters restored and VERIFIED).
set -euo pipefail
cd "$(dirname "$0")"
PY="$HOME/silm-venv/bin/python"
FC_DEV="$(ls /dev/serial/by-id/usb-ArduPilot_MatekH743_*-if00 2>/dev/null | head -1)"
mkdir -p state
if [ -e state/SIM_ACTIVE ]; then echo "already in sim mode (state/SIM_ACTIVE). Run exit_sim.sh first."; exit 2; fi
[ -n "$FC_DEV" ] || { echo "flight controller not found on USB"; exit 1; }
"$PY" fc_params.py version | tee state/version-before-sim.txt
grep -q "FLIGHT firmware" state/version-before-sim.txt || { echo "FC is not on flight firmware - refusing"; exit 1; }

STAMP="$(date +%Y%m%d-%H%M%S)"
echo "==> 1/4 saving the flight parameters"
"$PY" fc_params.py dump "state/flight-params-$STAMP.param"
ln -sf "flight-params-$STAMP.param" state/flight-params-latest.param
"$PY" fc_params.py mission-save "state/flight-mission-$STAMP.waypoints"
ln -sf "flight-mission-$STAMP.waypoints" state/flight-mission-latest.waypoints
touch state/SIM_ACTIVE          # from here on, exit_sim.sh is required

echo "==> 2/4 pausing the flight GPS bridge"
systemctl --user stop silm-gps-bridge

echo "==> 3/4 flashing the SIM firmware"
systemctl --user stop silm-router
"$PY" -u "$HOME/onboard/groundstation/vendor/ardupilot_uploader.py" --port \
  "/dev/serial/by-id/usb-ArduPilot_MatekH743-BL_*-if00,$FC_DEV" firmware/arduplane-4.7.3-MatekH743-SimOnHW.apj \
  2>&1 | tr -cd '[:print:]\r\n' | tr '\r' '\n' | grep -E "Found board|Erase|Verify : \[=+\] 100|Rebooting|ERROR|error" | uniq
sleep 10
SIM_DEV="$(ls /dev/serial/by-id/usb-ArduPilot_MatekH743-SimOnHW_*-if00 2>/dev/null | head -1)"
[ -n "$SIM_DEV" ] || { echo "sim firmware did not come up on USB"; exit 1; }
# the simulation's own router (the flight router stays stopped while in sim mode)
sed "s#@DEVICE@#$SIM_DEV#" sim-router.conf.in > state/sim-router.conf
systemd-run --user --unit=silm-sim-router --collect -p Restart=always -p RestartSec=2 "$HOME/.local/bin/mavlink-routerd" -c "$PWD/state/sim-router.conf"
sleep 3

echo "==> 4/4 simulator parameters"
"$PY" fc_params.py set sim_overlay.parm || true     # SIM_* appear only once the sim firmware runs
"$PY" fc_params.py reboot
"$PY" fc_params.py set sim_overlay.parm
"$PY" fc_params.py reboot
"$PY" fc_params.py version
echo
echo "SIM MODE. Fly the simulation with:  ./run_sim.sh"
echo "Back to flight configuration with:  ./exit_sim.sh   (do NOT fly before that)"
