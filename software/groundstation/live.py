"""Live view of the flight controller: what it is doing right now, its messages,
and every parameter (read, search, change).

One connection stays open in the background while the Live tab is used:
    - over the USB cable:             /dev/ttyACM0, COM3, ...
    - over 4G through the aircraft's Pi (mavlink-router, Tailscale):
                                      tcp:<Pi's Tailscale address>:5760
The page polls snapshot() about twice a second.

Only reading, except set_param (refused while the aircraft is armed). The
connection sends a ground-station heartbeat once a second (so the Pi's router
knows where to send replies); the aircraft's parameters keep the ground-station
failsafe off (FS_GCS_ENABL=0), so losing this link changes nothing in flight.
"""

from __future__ import annotations

import math
import threading
import time
from collections import deque

# the messages the page shows (latest of each is kept)
WATCH = ("HEARTBEAT", "ATTITUDE", "GLOBAL_POSITION_INT", "GPS_RAW_INT", "VFR_HUD", "SYS_STATUS",
         "BATTERY_STATUS", "HOME_POSITION", "EKF_STATUS_REPORT", "MCU_STATUS", "RC_CHANNELS",
         "SERVO_OUTPUT_RAW", "MISSION_CURRENT", "NAV_CONTROLLER_OUTPUT", "WIND", "SYSTEM_TIME",
         "AUTOPILOT_VERSION", "SCALED_PRESSURE", "RADIO_STATUS")
# asked for with MESSAGE_INTERVAL if they don't arrive by themselves (not saved on the FC)
WANT_HZ = {"ATTITUDE": 30, "GLOBAL_POSITION_INT": 33, "GPS_RAW_INT": 24, "VFR_HUD": 74,
           "SYS_STATUS": 1, "MISSION_CURRENT": 42, "EKF_STATUS_REPORT": 193}
PARAM_TYPE_REAL32 = 9
SEVERITY = ("EMERGENCY", "ALERT", "CRITICAL", "ERROR", "WARNING", "NOTICE", "INFO", "DEBUG")


def _clean(d: dict) -> dict:
    """A message as JSON-safe values (no NaN/inf, bytes as text)."""
    out = {}
    for k, v in d.items():
        if k == "mavpackettype":
            continue
        if isinstance(v, float) and not math.isfinite(v):
            v = None
        elif isinstance(v, (bytes, bytearray)):
            v = bytes(v).split(b"\0", 1)[0].decode(errors="replace")
        elif isinstance(v, list):
            v = [None if isinstance(x, float) and not math.isfinite(x) else x for x in v]
        out[k] = v
    return out


class LiveLink:
    """One background MAVLink connection; thread-safe for the HTTP handlers."""

    def __init__(self, open_fn=None):
        self._open_fn = open_fn or self._open
        self._lock = threading.Lock()
        self._send_lock = threading.Lock()
        self._param_cv = threading.Condition(self._lock)
        self._thread = None
        self._stop = threading.Event()
        self._reset(None, 115200)

    # ------------------------------------------------------------------ state
    def _reset(self, url, baud):
        self.url, self.baud = url, baud
        self.m = None
        self.state = "idle"                 # idle | connecting | connected | lost
        self.message = ""
        self.msgs: dict = {}                # type -> (time, dict)
        self.texts = deque(maxlen=200)      # (id, time, severity, text)
        self.text_id = 0
        self.params: dict = {}              # name -> {"value", "type", "index"}
        self.param_count = None
        self.param_fetch_t = None
        self.rx = deque(maxlen=400)         # receive times, for the rate
        self.last_hb = None
        self.asked_intervals = False
        self.connected_t = None
        self.last_param_t = None
        self.sys = 1                        # the flight controller's MAVLink system id

    @staticmethod
    def _open(url, baud):
        from pymavlink import mavutil
        return mavutil.mavlink_connection(url, baud=int(baud), source_system=255, source_component=190,
                                          autoreconnect=True, dialect="ardupilotmega")

    def start(self, url: str, baud: int = 115200) -> dict:
        url = (url or "").strip()
        if not url:
            return {"ok": False, "message": "enter the flight controller's port (USB) or tcp:<Pi address>:5760"}
        self.stop()
        with self._lock:
            self._reset(url, baud)
            self.state, self.message = "connecting", f"connecting to {url}…"
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="silm-live", daemon=True)
        self._thread.start()
        return {"ok": True, "message": f"connecting to {url}"}

    def stop(self) -> dict:
        self._stop.set()
        t = self._thread
        if t is not None and t.is_alive():
            t.join(timeout=3)
        self._thread = None
        with self._lock:
            m, self.m = self.m, None
            if self.state != "idle":
                self.state, self.message = "idle", "disconnected"
        if m is not None:
            try:
                m.close()
            except Exception:
                pass
        return {"ok": True, "message": "disconnected"}

    # ------------------------------------------------------------------ reader thread
    def _send(self, fn, *args):
        m = self.m
        if m is None:
            return False
        with self._send_lock:
            try:
                fn(m, *args)
                return True
            except Exception:
                return False

    def _run(self):
        from pymavlink import mavutil
        try:
            m = self._open_fn(self.url, self.baud)
        except Exception as exc:
            with self._lock:
                self.state, self.message = "lost", f"could not open {self.url}: {exc}"
            return
        with self._lock:
            self.m = m
        last_beat = 0.0
        while not self._stop.is_set():
            now = time.time()
            if now - last_beat >= 1.0:
                last_beat = now
                self._send(lambda mm: mm.mav.heartbeat_send(mavutil.mavlink.MAV_TYPE_GCS,
                                                            mavutil.mavlink.MAV_AUTOPILOT_INVALID, 0, 0, 0))
                self._housekeeping(now)
            try:
                msg = m.recv_match(blocking=True, timeout=0.2)
            except Exception as exc:          # serial unplugged, socket closed
                with self._lock:
                    self.state, self.message = "lost", f"connection error: {exc}"
                time.sleep(1.0)
                continue
            if msg is None:
                continue
            self._handle(msg)

    def _housekeeping(self, now):
        with self._lock:
            hb_age = None if self.last_hb is None else now - self.last_hb
            if self.state == "connected" and (hb_age is None or hb_age > 5):
                self.state, self.message = "lost", "no heartbeat from the flight controller for 5 s"
            ask = self.state == "connected" and not self.asked_intervals and hb_age is not None and \
                any(t not in self.msgs for t in WANT_HZ) and \
                (self.connected_t is not None and now - self.connected_t > 3)
            if ask:
                self.asked_intervals = True
            missing = [t for t in WANT_HZ if t not in self.msgs] if ask else []
            quiet = now - (self.last_param_t or self.param_fetch_t or now)
            refetch = self.param_fetch_t is not None and bool(self.param_count) and \
                len(self.params) < self.param_count and quiet > 3
        for t in missing:                     # 4 Hz; MESSAGE_INTERVAL is not stored on the FC
            self._send(lambda mm, mid=WANT_HZ[t]: mm.mav.command_long_send(
                self.sys, 1, 511, 0, mid, 250000, 0, 0, 0, 0, 0))
        if refetch:
            self._request_missing_params()

    def _handle(self, msg):
        t = msg.get_type()
        if t == "BAD_DATA":
            return
        src, comp = msg.get_srcSystem(), msg.get_srcComponent()
        now = time.time()
        with self._lock:
            self.rx.append(now)
            if t == "HEARTBEAT":
                if comp != 1 or msg.autopilot == 8:       # GPS bridge, other GCSs, the Pi
                    return
                if self.state != "connected":
                    self.state, self.message = "connected", f"connected to {self.url}"
                    self.connected_t = now
                    self.sys = src
                    if self.m is not None:
                        self.m.target_system, self.m.target_component = src, comp
                elif src != self.sys:
                    return
                self.last_hb = now
            elif src != self.sys and t != "RADIO_STATUS":
                return
            if t == "STATUSTEXT":
                self.text_id += 1
                self.texts.append((self.text_id, now, int(msg.severity), msg.text))
                return
            if t == "PARAM_VALUE":
                self.params[msg.param_id] = {"value": msg.param_value, "type": int(msg.param_type),
                                             "index": int(msg.param_index)}
                if msg.param_count and msg.param_count < 65535:
                    self.param_count = int(msg.param_count)
                self.last_param_t = now
                self._param_cv.notify_all()
                return
            if t in WATCH:
                self.msgs[t] = (now, msg.to_dict())

    # ------------------------------------------------------------------ for the page
    def _mode(self, hb: dict) -> str:
        from pymavlink import mavutil
        try:
            return mavutil.mode_mapping_bynumber(hb["type"]).get(hb["custom_mode"], str(hb["custom_mode"])) \
                if mavutil.mode_mapping_bynumber(hb["type"]) else str(hb["custom_mode"])
        except Exception:
            return str(hb.get("custom_mode"))

    def snapshot(self, since: int = 0) -> dict:
        now = time.time()
        with self._lock:
            rate = len([x for x in self.rx if now - x <= 2.0]) / 2.0
            out = {"state": self.state, "message": self.message, "url": self.url,
                   "rate": rate, "heartbeat_age": None if self.last_hb is None else round(now - self.last_hb, 1),
                   "params": {"have": len(self.params), "total": self.param_count,
                              "fetching": self.param_fetch_t is not None and
                              (not self.param_count or len(self.params) < self.param_count)},
                   "msgs": {k: {"age": round(now - t, 1), **_clean(d)} for k, (t, d) in self.msgs.items()},
                   "texts": [{"id": i, "t": tt, "severity": SEVERITY[s] if 0 <= s < 8 else str(s), "text": x}
                             for i, tt, s, x in self.texts if i > since]}
        hb = out["msgs"].get("HEARTBEAT")
        if hb:
            out["mode"] = self._mode(hb)
            out["armed"] = bool(hb["base_mode"] & 128)
        return out

    def param_list(self) -> dict:
        with self._lock:
            items = [{"name": n, "value": p["value"], "type": p["type"]} for n, p in sorted(self.params.items())]
            return {"ok": True, "params": items, "total": self.param_count}

    def fetch_params(self) -> dict:
        with self._lock:
            if self.state != "connected":
                return {"ok": False, "message": "not connected to the flight controller"}
            self.param_fetch_t, self.last_param_t = time.time(), None
        self._send(lambda mm: mm.mav.param_request_list_send(self.sys, 1))
        return {"ok": True, "message": "reading every parameter…"}

    def _request_missing_params(self):
        with self._lock:
            have = {p["index"] for p in self.params.values()}
            missing = [i for i in range(self.param_count or 0) if i not in have][:40]
            self.last_param_t = time.time()
        for i in missing:
            self._send(lambda mm, ix=i: mm.mav.param_request_read_send(self.sys, 1, b"", ix))

    def set_param(self, name: str, value) -> dict:
        name = str(name or "").strip().upper()
        try:
            value = float(value)
        except (TypeError, ValueError):
            return {"ok": False, "message": f"{name}: not a number"}
        if not math.isfinite(value):
            return {"ok": False, "message": f"{name}: not a number"}
        with self._lock:
            if self.state != "connected":
                return {"ok": False, "message": "not connected to the flight controller"}
            hb = self.msgs.get("HEARTBEAT")
            if hb and hb[1]["base_mode"] & 128:
                return {"ok": False, "message": "the aircraft is ARMED - disarm before changing parameters"}
            if name not in self.params:
                return {"ok": False, "message": f"{name}: no such parameter on this flight controller"}
            ptype = self.params[name]["type"] or PARAM_TYPE_REAL32
            old = self.params[name]["value"]
        for _attempt in range(3):
            self._send(lambda mm: mm.mav.param_set_send(self.sys, 1, name.encode(), value, ptype))
            deadline = time.time() + 2.0
            with self._param_cv:
                while time.time() < deadline:
                    p = self.params.get(name)
                    if p is not None and abs(p["value"] - value) <= 1e-5 * max(1.0, abs(value)):
                        return {"ok": True, "name": name, "value": p["value"], "old": old,
                                "message": f"{name} = {p['value']:g} (was {old:g}), read back from the flight controller"}
                    self._param_cv.wait(timeout=0.2)
        with self._lock:
            now_v = self.params.get(name, {}).get("value")
        return {"ok": False, "name": name, "value": now_v,
                "message": f"{name}: the flight controller did not take {value:g} (it says {now_v:g}) - "
                           "out of range, read-only, or the link is slow; try again"}

    def prearm(self) -> dict:
        with self._lock:
            if self.state != "connected":
                return {"ok": False, "message": "not connected to the flight controller"}
        self._send(lambda mm: mm.mav.command_long_send(self.sys, 1, 401, 0, 0, 0, 0, 0, 0, 0, 0))
        return {"ok": True, "message": "asked the flight controller to run its pre-arm checks; "
                                       "the problems appear under Messages (nothing listed = all OK)"}

    def param_file_text(self) -> str:
        with self._lock:
            return "".join(f"{n},{p['value']:.9g}\n" for n, p in sorted(self.params.items()))


# ---------------------------------------------------------------------- descriptions
# ArduPilot's own parameter documentation (the same text Mission Planner shows)
PARAM_DOCS_URL = "https://autotest.ardupilot.org/Parameters/ArduPlane/apm.pdef.json"
DOC_KEYS = {"DisplayName": "name", "Description": "desc", "Units": "units", "Range": "range",
            "Values": "values", "Bitmask": "bits", "RebootRequired": "reboot", "ReadOnly": "ro",
            "Increment": "step", "User": "user"}


def flatten_docs(pdef: dict) -> dict:
    """apm.pdef.json ({group: {NAME: {...}}}) -> {NAME: {name, desc, units, ...}}."""
    out = {}
    for group in pdef.values():
        if not isinstance(group, dict):
            continue
        for name, d in group.items():
            if isinstance(d, dict):
                out[name] = {DOC_KEYS[k]: v for k, v in d.items() if k in DOC_KEYS}
    return out


def param_docs(cache_dir: str, download: bool = False) -> dict:
    """The descriptions, from the cache; download=True fetches them (internet, once)."""
    import json
    import os
    import urllib.request
    path = os.path.join(cache_dir, "ArduPlane-params.json")
    if download:
        os.makedirs(cache_dir, exist_ok=True)
        req = urllib.request.Request(PARAM_DOCS_URL, headers={"User-Agent": "SILM-GroundStation"})
        with urllib.request.urlopen(req, timeout=60) as r:
            docs = flatten_docs(json.loads(r.read()))
        if len(docs) < 500:
            raise ValueError(f"the parameter descriptions look wrong ({len(docs)} entries)")
        tmp = path + ".part"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(docs, fh)
        os.replace(tmp, path)
    try:
        with open(path, encoding="utf-8") as fh:
            docs = json.load(fh)
        return {"ok": True, "docs": docs, "count": len(docs),
                "saved": time.strftime("%Y-%m-%d", time.localtime(os.path.getmtime(path)))}
    except (OSError, ValueError):
        return {"ok": False, "docs": {}, "count": 0,
                "message": "no parameter descriptions on this laptop yet (Download them, needs internet once)"}
