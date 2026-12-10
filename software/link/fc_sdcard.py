#!/usr/bin/env python3
"""SD card of the flight controller, through the Pi's mavlink-router.

    fc_sdcard.py check      list the SD card (MAVFTP) and the logging/scripting state
    fc_sdcard.py script     copy ardupilot/scripts/silm_gps_loss.lua to /APM/scripts
                            with the Ground Station's own fc.send_script, read it back

The Ground Station talks to the FC over its USB cable; on the Pi that cable is
owned by mavlink-routerd, so this connects to the router (tcp:127.0.0.1:5760)
with a component id the router routes replies to and locks onto the FC's own
heartbeat (sysid 1, comp 1), not the GPS bridge's.
"""
from __future__ import annotations

import argparse
import os
import sys
import time

os.environ.setdefault("MAVLINK20", "1")
os.environ.setdefault("MAVLINK_DIALECT", "ardupilotmega")
HERE = os.path.dirname(os.path.abspath(__file__))
ONBOARD = os.path.dirname(HERE)
sys.path.insert(0, ONBOARD)

from pymavlink import mavutil  # noqa: E402


def connect(url: str = "tcp:127.0.0.1:5760", *_a, **_k):
    m = mavutil.mavlink_connection(url, source_system=251, source_component=191)
    t0 = time.time()
    while time.time() - t0 < 30:
        m.mav.heartbeat_send(mavutil.mavlink.MAV_TYPE_GCS, mavutil.mavlink.MAV_AUTOPILOT_INVALID, 0, 0, 0)
        hb = m.recv_match(type="HEARTBEAT", blocking=True, timeout=1)
        if hb is not None and hb.get_srcSystem() == 1 and hb.get_srcComponent() == 1:
            m.target_system, m.target_component = 1, 1
            for _ in range(3):
                m.mav.heartbeat_send(mavutil.mavlink.MAV_TYPE_GCS, mavutil.mavlink.MAV_AUTOPILOT_INVALID, 0, 0, 0)
                time.sleep(0.3)
            return m
    raise SystemExit("no heartbeat from the flight controller")


def ftp_list(m, path: str) -> list[str] | None:
    """One MAVFTP ListDirectory request (first page). None = no answer / NAK."""
    import struct
    while m.recv_match(type="FILE_TRANSFER_PROTOCOL", blocking=True, timeout=0.3) is not None:
        pass                                                  # drop late replies
    seq = int(time.time() * 10) & 0xFFFF
    data = path.encode()
    p = struct.pack("<HBBBBBBI", seq, 0, 3, len(data), 0, 0, 0, 0) + data   # 3 = ListDirectory
    m.mav.file_transfer_protocol_send(0, 1, 1, list(p + bytes(251 - len(p))))
    t0 = time.time()
    while time.time() - t0 < 3:
        x = m.recv_match(type="FILE_TRANSFER_PROTOCOL", blocking=True, timeout=0.5)
        if x is None:
            continue
        r = bytes(x.payload)
        if struct.unpack("<H", r[:2])[0] != (seq + 1) & 0xFFFF:
            continue                                          # an older reply
        if r[3] != 128:                                       # 128 = ACK, 129 = NAK
            return None
        return [e for e in r[12:12 + r[4]].decode(errors="replace").split("\0") if e]
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["check", "script"])
    ap.add_argument("--fc", default="tcp:127.0.0.1:5760")
    a = ap.parse_args()
    from silm_recon import mavmission as mm
    if a.cmd == "check":
        m = connect(a.fc)
        for p in ("/", "/APM", "/APM/scripts"):
            entries = ftp_list(m, p)
            print(f"{p}: " + (" ".join(entries) if entries is not None else "COULD NOT LIST"))
        for n in ("SCR_ENABLE", "LOG_BACKEND_TYPE", "SLM_ENABLE"):
            print(n, mm.get_param(m, n, timeout=2.0))
        return 0
    from groundstation import fc
    fc.connect = lambda port, baud=115200, timeout=10.0: connect(port)
    r = fc.send_script(a.fc, os.path.join(ONBOARD, "ardupilot", "scripts", fc.SCRIPT_NAME))
    print(r["message"])
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
