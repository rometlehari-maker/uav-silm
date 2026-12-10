# SILM simulation on the REAL flight controller (separate from flight)

ArduPlane 4.7.3 built with ArduPilot's simulator inside ("Simulation on
Hardware") for the Matek H743-WING V3. The real FC runs the real flight code;
the plane, its GPS, IMU, compass, barometer and airspeed are simulated. No
real sensor or servo is used, so nothing has to be connected.

**Kept apart from the flight setup:**

| | Flight | Simulation |
|---|---|---|
| firmware | `firmware/arduplane-4.7.3-MatekH743-OFFICIAL-flight.apj` (firmware.ardupilot.org, git d9c5097c) | `firmware/arduplane-4.7.3-MatekH743-SimOnHW.apj` (built here) |
| USB name | `usb-ArduPilot_MatekH743_*` | `usb-ArduPilot_MatekH743-SimOnHW_*` |
| router | `silm-router` (user service, `~/onboard/link/mavlink-router.conf`) | `silm-sim-router` (transient, `state/sim-router.conf`) |
| GPS | modem GNSS via `silm-gps-bridge` | simulated (`GPS1_TYPE=100`), bridge stopped |
| parameters | the FC's flight set | flight set + `sim_overlay.parm` |

`enter_sim.sh` saves **every** FC parameter first (`state/flight-params-*.param`);
`exit_sim.sh` flashes the official firmware back, restores that snapshot and
**verifies it parameter by parameter** — it refuses to leave sim mode if anything
differs. `state/SIM_ACTIVE` exists while in sim mode. **Never fly in sim mode.**

## Use (on the Pi, in `~/silm-sim-hw`: a copy of this folder without `ardupilot/` and the compiler)

```bash
./enter_sim.sh          # ~2 min
./run_sim.sh --wind 5   # survey flight with the Ground Station's mission builder + grading
./exit_sim.sh           # ~2 min, ends with "FLIGHT configuration restored and verified"
```
`run_sim.sh` runs the repository's `onboard/tools/sitl_failsafe_test.py` (same
mission, same checks as the Ground Station's Simulator tab) against the board;
results in `results/<time>/` (`log.txt`, `track.csv`, `result.json`).
GPS-fault scenarios: `./run_sim.sh --fault jam` (jammed: blackout, then a
flickering wrong fix) or `--fault disable` (GPS gone). They test
`silm_gps_loss.lua`, which lives on the FC's microSD card (`/APM/scripts`, copy it
with `~/onboard/link/fc_sdcard.py script`). The jamming model is random: run it a
few times.

## Rebuild the sim firmware (laptop)

```bash
cd ~/Projects/UAV-SILM-final/simulation/ardupilot          # Plane-4.7.3 + ardupilot-simonhw.patch
cp -r ../hwdef-MatekH743-SimOnHW libraries/AP_HAL_ChibiOS/hwdef/MatekH743-SimOnHW
export PATH=$PWD/../gcc-arm-none-eabi-10-2020-q4-major/bin:$PATH   # + python with empy==3.3.4 pexpect
./waf configure --board MatekH743-SimOnHW && ./waf plane
```
`ardupilot-simonhw.patch` fixes two gaps in Simulation-on-Hardware:
- `SIMState.cpp`: the simulated pitot pressure was not fed to `ARSPD_TYPE=100`;
  computed as PC SITL does.
- `AP_GPS_SITL.cpp` (`GPS1_TYPE=100`): always reported a perfect 3D fix and
  ignored `SIM_GPS1_ENABLE` / `SIM_GPS1_JAM`, so GPS-fault tests did nothing. Now
  `ENABLE=0` gives no fix and `JAM=1` runs PC SITL's jamming model (`SIM_GPS.cpp`).
