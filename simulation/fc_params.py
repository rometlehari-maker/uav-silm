#!/usr/bin/env python3
"""Flight-controller parameter snapshot / restore / verify (SIM kit helper).

    fc_params.py dump    FILE   save every parameter of the FC to FILE
    fc_params.py restore FILE   write back every parameter whose value differs
    fc_params.py verify  FILE   compare the FC with FILE; exit 1 on any difference
    fc_params.py set     FILE   write the NAME,VALUE lines of FILE (an overlay)

Used to guarantee that the simulation leaves NOTHING behind: before the sim
firmware goes on, the flight parameters are dumped; after the flight firmware is
back, they are restored and verified parameter by parameter.
Connection: --fc (default the Pi's mavlink-routerd local endpoint).
"""
from __future__ import annotations

import argparse
import os
import sys
import time

os.environ.setdefault("MAVLINK20", "1")
os.environ.setdefault("MAVLINK_DIALECT", "ardupilotmega")
from pymavlink import mavutil  # noqa: E402

# change by themselves (counters, calibrations done at every boot, detected IDs)
VOLATILE_PREFIX = ("STAT_", "SIM_")
VOLATILE = {"ARSPD_OFFSET", "ARSPD2_OFFSET", "BARO1_GND_PRESS", "BARO2_GND_PRESS",
            "BARO3_GND_PRESS", "GND_ABS_PRESS", "GND_TEMP", "INS_GYROFFS_X", "INS_GYROFFS_Y",
            "INS_GYROFFS_Z", "INS_GYR2OFFS_X", "INS_GYR2OFFS_Y", "INS_GYR2OFFS_Z",
            "INS_GYR3OFFS_X", "INS_GYR3OFFS_Y", "INS_GYR3OFFS_Z", "FORMAT_VERSION",
            "SYSID_SW_MREV"}


# detected hardware IDs, calibration temperatures, mission count (missions are
# saved/restored separately: mission-save / mission-restore)
VOLATILE_SUFFIX = ("_DEVID", "_CALTEMP")


def volatile(name: str) -> bool:
    return (name.startswith(VOLATILE_PREFIX) or name in VOLATILE or name.endswith(VOLATILE_SUFFIX)
            or "_DEV_ID" in name or (name.startswith("INS_") and name.endswith("_ID"))
            or name == "MIS_TOTAL")


def connect(url: str):
    m = mavutil.mavlink_connection(url, source_system=251, source_component=190)  # comp 0 gets no routed replies
    t0 = time.time()
    while time.time() - t0 < 30:
        m.mav.heartbeat_send(mavutil.mavlink.MAV_TYPE_GCS, mavutil.mavlink.MAV_AUTOPILOT_INVALID, 0, 0, 0)
        hb = m.recv_match(type="HEARTBEAT", blocking=True, timeout=1)
        if hb is not None and hb.get_srcSystem() == 1 and hb.get_srcComponent() == 1:
            m.target_system, m.target_component = 1, 1
            for _ in range(3):        # let the router and the FC learn the route back to us
                m.mav.heartbeat_send(mavutil.mavlink.MAV_TYPE_GCS, mavutil.mavlink.MAV_AUTOPILOT_INVALID, 0, 0, 0)
                time.sleep(0.3)
            return m
    raise SystemExit("no heartbeat from the flight controller")


def fetch_all(m) -> dict:
    """Every parameter (re-requests the list until none are missing)."""
    p, total = {}, None
    for _attempt in range(4):
        m.mav.param_request_list_send(1, 1)
        last = time.time()
        while time.time() - last < 4:
            x = m.recv_match(type="PARAM_VALUE", blocking=True, timeout=1)
            if x:
                p[x.param_id] = x.param_value
                total = x.param_count
                last = time.time()
        if total and len(p) >= total:
            return p
    raise SystemExit(f"got {len(p)} of {total} parameters - try again")


def fetch_one(m, name: str):
    m.mav.param_request_read_send(1, 1, name.encode(), -1)
    t0 = time.time()
    while time.time() - t0 < 3:
        x = m.recv_match(type="PARAM_VALUE", blocking=True, timeout=0.5)
        if x and x.param_id == name:
            return x.param_value
    return None


def read_file(path: str) -> dict:
    out = {}
    for line in open(path):
        body = line.split("#", 1)[0].strip()
        if not body:
            continue
        name, _, val = body.replace("\t", ",").replace(" ", ",").partition(",")
        out[name.strip()] = float(val.strip(", "))
    return out


def same(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-5 * max(1.0, abs(a), abs(b))


def set_param(m, name: str, value: float) -> bool:
    for _ in range(4):
        m.mav.param_set_send(1, 1, name.encode(), float(value), mavutil.mavlink.MAV_PARAM_TYPE_REAL32)
        t0 = time.time()
        while time.time() - t0 < 1.5:
            x = m.recv_match(type="PARAM_VALUE", blocking=True, timeout=0.5)
            if x and x.param_id == name:
                if same(x.param_value, value):
                    return True
                break
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["dump", "restore", "verify", "set", "reboot", "version", "mission-save", "mission-restore"])
    ap.add_argument("file", nargs="?")
    ap.add_argument("--fc", default="tcp:127.0.0.1:5760")
    a = ap.parse_args()
    m = connect(a.fc)
    if a.cmd == "reboot":
        m.mav.command_long_send(1, 1, mavutil.mavlink.MAV_CMD_PREFLIGHT_REBOOT_SHUTDOWN, 0, 1, 0, 0, 0, 0, 0, 0)
        ack = m.recv_match(type="COMMAND_ACK", blocking=True, timeout=5)
        print("reboot", "accepted" if ack and ack.result == 0 else f"answer {ack}")
        time.sleep(12)
        connect(a.fc)
        print("flight controller is back")
        return 0
    if a.cmd == "version":
        x = None
        for _ in range(3):
            m.mav.command_long_send(1, 1, mavutil.mavlink.MAV_CMD_REQUEST_MESSAGE, 0, 148, 0, 0, 0, 0, 0, 0)
            x = m.recv_match(type="AUTOPILOT_VERSION", blocking=True, timeout=3)  # the COMMAND_ACK is skipped
            if x is not None:
                break
        sim = fetch_one(m, "SIM_OPOS_LAT") is not None
        v = x.flight_sw_version if x is not None else 0
        print(f"ArduPlane {v >> 24 & 255}.{v >> 16 & 255}.{v >> 8 & 255} git "
              f"{bytes(x.flight_custom_version).decode(errors='replace') if x is not None else '?'} "
              f"{'SIM-ON-HARDWARE' if sim else 'FLIGHT firmware (no simulator)'}")
        return 0
    if a.cmd in ("mission-save", "mission-restore"):
        sys.path.insert(0, os.path.expanduser("~/onboard"))
        from silm_recon import mavmission as mm
        if a.cmd == "mission-save":
            items = mm.download(m)
            with open(a.file, "w") as fh:
                fh.write(mm.to_wpl(items) if items else "QGC WPL 110\n")
            print(f"saved the FC's mission ({max(len(items) - 1, 0)} items) to {a.file}")
            return 0
        items = mm.from_wpl(open(a.file).read())
        if len(items) > 1:                      # items[0] is home; 1 item = no mission
            mm.upload(m, items)
        else:
            m.mav.mission_clear_all_send(1, 1)
            m.recv_match(type="MISSION_ACK", blocking=True, timeout=5)
        back = mm.download(m)
        ok = len(back) == len(items) or (len(items) <= 1 and len(back) <= 1)
        print(("restored" if ok else "FAILED to restore") + f" the mission ({max(len(items) - 1, 0)} items)")
        return 0 if ok else 1
    if a.cmd == "dump":
        p = fetch_all(m)
        with open(a.file, "w") as fh:
            for k in sorted(p):
                fh.write(f"{k},{p[k]:.9g}\n")
        print(f"saved {len(p)} parameters to {a.file}")
        return 0
    want = read_file(a.file)
    if a.cmd == "set":
        bad = [n for n, v in want.items() if not set_param(m, n, v)]
        print(f"set {len(want) - len(bad)} of {len(want)}" + (f"; FAILED: {bad}" if bad else ""))
        return 1 if bad else 0
    have = fetch_all(m)
    if a.cmd == "restore":
        diff = [n for n, v in want.items() if not volatile(n) and n in have and not same(have[n], v)]
        bad = [n for n in diff if not set_param(m, n, want[n])]
        print(f"restored {len(diff) - len(bad)} parameters: {', '.join(diff) or 'none differed'}")
        if bad:
            print(f"FAILED: {bad}")
        return 1 if bad else 0
    # verify
    problems = []
    for n, v in want.items():
        if volatile(n):
            continue
        if n not in have:
            problems.append(f"{n}: missing on the FC (file {v:g})")
        elif not same(have[n], v):
            problems.append(f"{n}: FC {have[n]:g} != file {v:g}")
    for n in have:
        if n not in want and not volatile(n):
            problems.append(f"{n}: on the FC ({have[n]:g}) but not in the file")
    if problems:
        print("DIFFERENT:\n  " + "\n  ".join(problems))
        return 1
    print(f"IDENTICAL: all {len([n for n in want if not volatile(n)])} parameters match {a.file}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
