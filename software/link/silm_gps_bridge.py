#!/usr/bin/env python3
"""SIM7600E-H GNSS -> ArduPilot GPS_INPUT bridge (runs on the Pi).

The modem's GNSS receiver outputs NMEA on its USB "NMEA" port. This program
reads it, builds one MAVLink GPS_INPUT message per fix epoch and sends it to
the flight controller (through mavlink-routerd), so the FC uses the modem's
GNSS as GPS 1 (FC parameter GPS1_TYPE = 14, "MAVLink").

Nothing is invented: fields the NMEA does not give are flagged "ignore" in
GPS_INPUT, and with no fix it sends fix_type 1 (receiver present, no fix), so
the FC knows the receiver is alive but won't use a position.

Usage:
    silm_gps_bridge.py [--nmea PORT] [--at PORT] [--fc MAVLINK_URL]
Defaults fit the SIM7600E-H in RNDIS mode (USB PID 9011), interfaces 3 and 4.
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import json
import math
import os
import sys
import time

os.environ.setdefault("MAVLINK20", "1")
os.environ.setdefault("MAVLINK_DIALECT", "ardupilotmega")

import serial  # noqa: E402
from pymavlink import mavutil  # noqa: E402

SIMTECH = "/dev/serial/by-id/usb-SimTech__Incorporated_SimTech__Incorporated_*-if{:02d}-port0"
GPS_EPOCH = dt.datetime(1980, 1, 6, tzinfo=dt.timezone.utc)
LEAP_SECONDS = 18          # GPS - UTC (unchanged since 2017)
KNOT = 0.514444
STATUS_FILE = "/run/user/{uid}/silm-gps.json"

IGN_ALT, IGN_HDOP, IGN_VDOP, IGN_VEL_H, IGN_VEL_V = 1, 2, 4, 8, 16
IGN_SPD_ACC, IGN_H_ACC, IGN_V_ACC = 32, 64, 128


def find_port(iface: int) -> str | None:
    hits = sorted(glob.glob(SIMTECH.format(iface)))
    return hits[0] if hits else None


def nmea_ok(line: str) -> bool:
    if not line.startswith("$") or "*" not in line:
        return False
    body, _, cs = line[1:].partition("*")
    c = 0
    for ch in body:
        c ^= ord(ch)
    try:
        return int(cs[:2], 16) == c
    except ValueError:
        return False


def _f(s: str) -> float | None:
    try:
        return float(s) if s != "" else None
    except ValueError:
        return None


def _same_time(a: str, b: str) -> bool:
    try:
        return abs(float(a) - float(b)) < 0.005
    except ValueError:
        return a == b


def _latlon(v: str, hemi: str) -> float | None:
    if not v:
        return None
    deg_len = 2 if hemi in "NS" else 3
    d = float(v[:deg_len]) + float(v[deg_len:]) / 60.0
    return -d if hemi in "SW" else d


class Epoch:
    """Collects the sentences of one fix epoch (same UTC time)."""

    def __init__(self):
        self.reset(None)

    def reset(self, t):
        self.t = t                # "hhmmss.ss"
        self.lat = self.lon = self.alt = None
        self.quality = 0          # GGA fix quality
        self.mode = 1             # GSA 1 none, 2 2D, 3 3D
        self.sats = None
        self.hdop = self.vdop = None
        self.speed = self.course = None
        self.date = None          # "ddmmyy"
        self.h_err = self.v_err = self.vel_err = None


def gps_time(date: str, t: str):
    d = dt.datetime.strptime(date + t.split(".")[0], "%d%m%y%H%M%S").replace(tzinfo=dt.timezone.utc)
    frac = float("0." + t.split(".")[1]) if "." in t else 0.0
    secs = (d - GPS_EPOCH).total_seconds() + LEAP_SECONDS + frac
    week = int(secs // 604800)
    return week, int(round((secs - week * 604800) * 1000))


class Bridge:
    def __init__(self, fc_url: str, verbose: bool = False):
        self.fc = mavutil.mavlink_connection(fc_url, source_system=200, source_component=220)
        self.ep = Epoch()
        self.last_date = None
        self.verbose = verbose
        self.sent = 0
        self.last_status = 0.0
        self.last_hb = 0.0
        self.last_nofix = 0.0
        self.status_path = STATUS_FILE.format(uid=os.getuid())

    # ---------------------------------------------------------------- NMEA
    def feed(self, line: str):
        if not nmea_ok(line):
            return
        f = line[1:].split("*")[0].split(",")
        kind = f[0][2:]
        if kind in ("GGA", "RMC", "GNS", "PQXFI") or f[0] == "PQXFI":
            t = f[1]
            if t:
                if self.ep.t and not _same_time(t, self.ep.t):
                    self.flush()
                if not self.ep.t:
                    self.ep.reset(t)
        e = self.ep
        if kind == "GGA" and len(f) >= 10:
            e.lat, e.lon = _latlon(f[2], f[3]), _latlon(f[4], f[5])
            e.quality = int(f[6] or 0)
            e.sats = max(e.sats or 0, int(f[7])) if f[7] else e.sats
            e.hdop = _f(f[8]) if e.hdop is None else e.hdop
            e.alt = _f(f[9])
            if not f[1]:                       # no time yet = no fix: report "no fix" (5 Hz)
                if e.t:
                    self.flush()
                    e.lat = e.lon = e.alt = None
                    e.quality = 0
                if time.time() - self.last_nofix >= 0.2:
                    self.last_nofix = time.time()
                    e.t = ""
                    self.flush()
        elif kind == "RMC" and len(f) >= 10:
            if f[2] == "A":
                e.speed = _f(f[7])
                e.course = _f(f[8])
            if f[9]:
                e.date = self.last_date = f[9]
        elif kind == "GSA" and len(f) >= 18:
            mode = int(f[2] or 1)
            e.mode = max(e.mode, mode)
            e.hdop = _f(f[16]) or e.hdop
            e.vdop = _f(f[17]) or e.vdop
        elif kind == "GNS" and len(f) >= 8 and f[7]:
            e.sats = max(e.sats or 0, int(f[7]))
        elif f[0] == "PQXFI" and len(f) >= 10:
            # Qualcomm: time,lat,N,lon,E,alt,horiz err,vert err,vel err (68 %, metres)
            e.h_err, e.v_err, e.vel_err = _f(f[7]), _f(f[8]), _f(f[9])

    # ------------------------------------------------------------ GPS_INPUT
    def flush(self):
        e = self.ep
        if e.t is None:
            return
        date = e.date or self.last_date
        has_fix = e.quality > 0 and e.lat is not None and e.lon is not None
        fix = 1
        if has_fix:
            fix = 3 if (e.mode == 3 and e.alt is not None) else 2
        ign = 0
        week = week_ms = 0
        if date and e.t:
            week, week_ms = gps_time(date, e.t)
        vn = ve = 0.0
        if has_fix and e.speed is not None and e.course is not None:
            v = e.speed * KNOT
            vn, ve = v * math.cos(math.radians(e.course)), v * math.sin(math.radians(e.course))
        else:
            ign |= IGN_VEL_H
        ign |= IGN_VEL_V                       # NMEA has no vertical velocity
        if e.alt is None:
            ign |= IGN_ALT
        if e.hdop is None:
            ign |= IGN_HDOP
        if e.vdop is None:
            ign |= IGN_VDOP
        if e.h_err is None:
            ign |= IGN_H_ACC
        if e.v_err is None:
            ign |= IGN_V_ACC
        if e.vel_err is None:
            ign |= IGN_SPD_ACC
        self.fc.mav.gps_input_send(
            int(time.time() * 1e6), 0, ign, week_ms, week, fix,
            int(round((e.lat or 0) * 1e7)), int(round((e.lon or 0) * 1e7)), float(e.alt or 0),
            float(e.hdop or 99.99), float(e.vdop or 99.99), vn, ve, 0.0,
            float(e.vel_err or 0), float(e.h_err or 0), float(e.v_err or 0),
            int(e.sats or 0), 0)
        self.sent += 1
        while self.fc.recv_msg() is not None:   # drain what the router sends us
            pass
        now = time.time()
        if now - self.last_status > 1.0:
            self.last_status = now
            st = {"time": now, "utc": e.t, "fix_type": fix, "lat": e.lat, "lon": e.lon, "alt": e.alt,
                  "sats": e.sats, "hdop": e.hdop, "h_err": e.h_err, "sent": self.sent}
            try:
                tmp = self.status_path + ".tmp"
                with open(tmp, "w") as fh:
                    json.dump(st, fh)
                os.replace(tmp, self.status_path)
            except OSError:
                pass
            if self.verbose:
                print(json.dumps(st), flush=True)
        if now - self.last_hb > 1.0:           # so the router/FC see this component
            self.last_hb = now
            self.fc.mav.heartbeat_send(mavutil.mavlink.MAV_TYPE_GPS, mavutil.mavlink.MAV_AUTOPILOT_INVALID, 0, 0, 0)
        e.reset(None)


def at_command(port: str, cmd: str, wait: float = 2.0) -> str:
    with serial.Serial(port, 115200, timeout=0.3) as s:
        s.reset_input_buffer()
        s.write((cmd + "\r").encode())
        end, buf = time.time() + wait, b""
        while time.time() < end and b"OK" not in buf and b"ERROR" not in buf:
            buf += s.read(512)
        return buf.decode(errors="replace")


def ensure_gnss_on(at_port: str | None):
    """Turn the modem's GNSS on (it also has CGPSAUTO=1, so normally it is)."""
    if not at_port:
        return
    try:
        r = at_command(at_port, "AT+CGPS?")
        if "+CGPS: 0" in r:
            at_command(at_port, "AT+CGPS=1", 4)
            print("GNSS was off: switched on", flush=True)
    except (serial.SerialException, OSError) as exc:
        print(f"AT port {at_port}: {exc}", flush=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--nmea", help="NMEA port (default: SIM7600 interface 3)")
    ap.add_argument("--at", help="AT port (default: SIM7600 interface 4)")
    ap.add_argument("--fc", default="udpout:127.0.0.1:14552",
                    help="MAVLink connection to the FC (default: mavlink-routerd endpoint)")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args(argv)
    bridge = Bridge(a.fc, a.verbose)
    while True:
        nmea = a.nmea or find_port(3)
        if not nmea:
            print("modem NMEA port not found; waiting", flush=True)
            time.sleep(3)
            continue
        ensure_gnss_on(a.at or find_port(4))
        try:
            with serial.Serial(nmea, 115200, timeout=2) as s:
                print(f"reading NMEA from {nmea}, sending GPS_INPUT to {a.fc}", flush=True)
                silent = 0
                while True:
                    raw = s.readline()
                    if not raw:
                        silent += 1
                        if silent >= 5:          # 10 s without NMEA: GNSS off?
                            ensure_gnss_on(a.at or find_port(4))
                            silent = 0
                        continue
                    silent = 0
                    bridge.feed(raw.decode("ascii", errors="ignore").strip())
        except (serial.SerialException, OSError) as exc:
            print(f"NMEA port lost ({exc}); retrying", flush=True)
            time.sleep(2)


if __name__ == "__main__":
    sys.exit(main())
