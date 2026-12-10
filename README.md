# UAV-SILM: the whole system in one folder

A fixed-wing survey drone that flies a mission by itself, recognises **animals and
vehicles** from the air, and reports to a laptop over 4G.

```
 Laptop (Ground Station, browser)  ── 4G / Tailscale or Wi-Fi ──  Raspberry Pi 4 (on the aircraft)
   mission planning, live data,                                    detection (camera), agent,
   every FC parameter, camera +                                    MAVLink router, modem GPS
   detections                                                            │ USB (MAVLink)
                                                                   Flight controller (Matek H743)
                                                                   ArduPlane 4.7.3 + GPS-loss script
```

## What is where

| Folder | What it is | Runs on |
| --- | --- | --- |
| `software/` | The project's software (the `onboard/` folder of the repository, version 2.3.3, plus everything added since). Inside: | |
| `software/silm_recon/`, `run.py`, `config.yaml` | The flight program: camera, **object detection** (animals, vehicles), geo-tagging, saved pictures; the agent that talks to the laptop | Pi (`~/onboard`) |
| `software/link/` | 4G link, MAVLink router, modem-GPS bridge, Pi services, root setup scripts | Pi |
| `software/groundstation/` | **The laptop interface**: mission planner, Live & parameters (sensor data, map, camera with detections, all FC parameters), simulator, flights, training, tools | Laptop |
| `software/ardupilot/` | Flight parameters and the GPS-loss Lua script for the flight controller | FC |
| `software/models/` | Detection models (the standard COCO model is downloaded onto the Pi by `pi/install.sh`) | Pi |
| `software/pi/`, `software/systemd/` | Pi installer and its services | Pi |
| `software/tools/`, `training/`, `tests/`, `packaging/`, `planner/` | Preflight check, model evaluation, training new objects, tests (pytest), app builds, survey geometry | Laptop / Pi |
| `software/*.md` | Manuals: `FLIGHT_READY.md` (the path to a first flight), `GROUND_STATION.md`, `GUIDES.md`, `SITL_HOWTO.md`, `HANDOFF.md` | |
| `flight-controller/` | Official firmware (`.apj`), the FC's current parameters (28 Nov), the generated flight and hardware parameter files, the factory parameters | FC |
| `simulation/` | Simulation on the real flight controller (separate firmware, parameters saved and verified on exit) | Pi + FC |
| `test-images/` | Real photos of animals and vehicles to test detection without a camera | Pi |
| `deploy_to_pi.sh` | Copies `software/` and `simulation/` to the Pi and restarts its programs | Laptop |
| `docs/` | Links to the system guide and the file overview | |
| `UAV-SILM-old/` | Not part of the working system: the project website repository (www.uavsilm.eu: pages, CFD, photos) | |

On the Pi: `~/onboard` (= `software/`), `~/silm-venv`, `~/silm-sim-hw` (= `simulation/`
without the ArduPilot source), `~/silm-settings` (settings from the Ground Station,
hotspot password), `~/silm_captures` (pictures and detections from flights).

## Start the laptop interface

```bash
cd ~/Projects/UAV-SILM-final/software
./start_ground_station.sh          # opens http://127.0.0.1:8765
```

- **Mission planning:** tabs 2 Aircraft and 3 Mission (draw the area on the map), then 5 Send to aircraft.
- **Everything live:** tab **◉ Live & parameters** → connect to
  `tcp:100.101.206.28:5760` (4G, Tailscale on the laptop in the same account),
  `tcp:192.168.68.55:5760` (home Wi-Fi) or `/dev/ttyACM0` (USB straight to the FC). It shows:
  flight mode, attitude, GPS, speeds, battery, position estimate, map with the mission,
  the FC's messages and sensors, **the aircraft computer's status and the camera picture with
  the detected animals and vehicles drawn on it**, and every FC parameter (search, change).

## Object detection

- The Pi runs the **COCO SSD MobileNet** model (on its CPU, ~0.6 s per picture with the
  central region in 2×2 tiles). Kept classes (`software/config.yaml` → `targets`):
  car, truck, bus, motorcycle, bicycle, train, boat, airplane, cow, sheep, horse, dog,
  cat, bird, bear, elephant, zebra, giraffe, plus the farm classes of a trained model.
- **In flight** (armed, AUTO, above the picture height) it saves geo-tagged pictures of what
  it finds. **On the ground**, while the Live tab shows the camera, it runs on that picture
  once a second and the laptop draws the boxes.
- Tested on the Pi with the photos in `test-images/` (9 Dec): sheep, horses, cars and a truck
  were found. Limits: the standard model learned from ground-level photos, so from high
  above it misses most cattle and cars. The ready-made farm model `silm_oi` finds cattle and
  sheep from above better; teach it your own aerial pictures (Ground Station tab 9).
- **The camera is not connected yet.** It is the SIYI A2 mini: its Ethernet into the Pi's
  Ethernet port, 12 V power, camera at 192.168.144.25. Then once, on the Pi:
  `bash ~/onboard/pi/install.sh` **without** `--no-camera-net` (gives the Pi's Ethernet
  192.168.144.20; the laptop cable `ssh lan` then stops working, use Wi-Fi or Tailscale),
  reboot, check with `ping -c 3 192.168.144.25` and `~/silm-venv/bin/python3 tools/preflight.py`,
  and calibrate the lens (`software/FLIGHT_READY.md` §3.4).

Test detection without a camera (on the Pi):

```bash
cd ~/onboard && ~/silm-venv/bin/python tools/eval_model.py \
  --model models/coco_ssd_mobilenet_v1_quant.tflite --labels models/coco_labels.txt \
  --images ~/silm_testimgs --out ~/silm_testimgs/out --score 0.4
```

## Information flow

| From → to | How | What |
| --- | --- | --- |
| FC → Pi | USB, MAVLink, `mavlink-routerd` (TCP 5760, UDP 14550/14551/14552) | All telemetry; parameters; the script over MAVFTP |
| Modem → FC | `silm_gps_bridge.py`, MAVLink `GPS_INPUT` 10 Hz | GPS position (GPS1_TYPE=14) |
| Pi → laptop | Router TCP 5760 over Tailscale/Wi-Fi | Live telemetry, messages, parameters |
| Pi → laptop | Agent HTTP port 8080 | Pi status, camera picture + detections, flights |
| Laptop → Pi / FC | Ground Station | Mission, parameters, settings, models, software |

## Status (9 Dec 2026)

Working and tested: FC firmware, parameters and GPS-loss script; Pi services; laptop ↔ Pi ↔ FC
over Wi-Fi (and over 4G on 28 Nov, while the SIM worked); detection on the Pi with the
result shown on the laptop; simulation on the real FC (all GPS-loss scenarios passed).

**Open:**

1. **SIM card not detected** ("SIM not inserted"): re-seat it. Until then no 4G.
2. **The Pi has no internet even on Wi-Fi** while 4G is down (the modem's dead route wins).
   Fix, once, needs the Pi's sudo password:
   `ssh -t lan 'sudo bash /home/silm/onboard/link/net_fallback_root.sh'`.
   Then Tailscale can log in again (if it asks, `sudo tailscale up --hostname=uav-silm`).
3. Camera not connected (see above). No compass; airspeed sensor unreliable; accelerometer not
   calibrated; no servos, motor or battery yet: see the system guide (`docs/`).
4. Nothing here is in a git repository: the public GitHub repository dropped the flight
   software on 2 Dec. Keep a copy of this folder on another disk.
