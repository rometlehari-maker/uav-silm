"""Live tab (groundstation/live.py) against a small fake flight controller over UDP:
connecting, ignoring other MAVLink systems (the Pi's GPS bridge), reading every
parameter, changing one (read back), refusing while armed, the pre-arm check."""

import os
import socket
import threading
import time

os.environ.setdefault("MAVLINK20", "1")
os.environ.setdefault("MAVLINK_DIALECT", "ardupilotmega")

from pymavlink import mavutil  # noqa: E402

from groundstation import live  # noqa: E402
from groundstation.app import Station  # noqa: E402


def free_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class FakeFC:
    """ArduPlane-ish: heartbeats, ATTITUDE, PARAM_* and the pre-arm command."""

    def __init__(self, port):
        self.m = mavutil.mavlink_connection(f"udpin:127.0.0.1:{port}", source_system=1, source_component=1)
        self.params = {"GPS1_TYPE": (14.0, 2), "SCR_ENABLE": (1.0, 2), "RTL_ALTITUDE": (100.0, 9)}
        self.read_only = {"SCR_ENABLE"}
        self.armed = False
        self.stop = threading.Event()
        self.t = threading.Thread(target=self.run, daemon=True)
        self.t.start()

    def send_param(self, name, i):
        v, t = self.params[name]
        self.m.mav.param_value_send(name.encode(), v, t, len(self.params), i)

    def run(self):
        last = 0
        talking = False
        while not self.stop.is_set():
            msg = self.m.recv_match(blocking=True, timeout=0.05)
            if msg is not None:
                talking = True
                t = msg.get_type()
                if t == "PARAM_REQUEST_LIST":
                    for i, n in enumerate(sorted(self.params)):
                        self.send_param(n, i)
                elif t == "PARAM_REQUEST_READ":
                    names = sorted(self.params)
                    n = msg.param_id if msg.param_index < 0 else names[msg.param_index]
                    self.send_param(n, names.index(n))
                elif t == "PARAM_SET" and msg.param_id in self.params:
                    if msg.param_id not in self.read_only:
                        self.params[msg.param_id] = (msg.param_value, self.params[msg.param_id][1])
                    self.send_param(msg.param_id, sorted(self.params).index(msg.param_id))
                elif t == "COMMAND_LONG" and msg.command == 401:
                    self.m.mav.statustext_send(3, b"PreArm: Compass 1 not healthy")
            if talking and time.time() - last > 0.3:
                last = time.time()
                base = 1 | (128 if self.armed else 0)
                self.m.mav.heartbeat_send(1, 3, base, 11, 3)          # fixed wing, ArduPilot, RTL
                self.m.mav.attitude_send(0, 0.1, -0.05, 1.0, 0, 0, 0)
                # the Pi's GPS bridge talks on the same link: must not be taken for the FC
                self.m.mav.srcSystem, self.m.mav.srcComponent = 200, 220
                self.m.mav.heartbeat_send(20, 8, 0, 0, 0)
                self.m.mav.attitude_send(0, 3.0, 3.0, 3.0, 0, 0, 0)
                self.m.mav.srcSystem, self.m.mav.srcComponent = 1, 1


def wait(cond, timeout=8):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if cond():
            return True
        time.sleep(0.05)
    return False


def test_live_link_against_a_fake_flight_controller():
    port = free_port()
    fcsim = FakeFC(port)
    link = live.LiveLink()
    try:
        assert link.start("")["ok"] is False
        assert link.start(f"udpout:127.0.0.1:{port}")["ok"]
        assert wait(lambda: link.snapshot()["state"] == "connected"), link.snapshot()
        assert wait(lambda: "ATTITUDE" in link.snapshot()["msgs"])
        s = link.snapshot()
        assert s["mode"] == "RTL" and s["armed"] is False
        assert abs(s["msgs"]["ATTITUDE"]["roll"] - 0.1) < 1e-6          # not the bridge's 3.0
        # every parameter
        assert link.fetch_params()["ok"]
        assert wait(lambda: link.snapshot()["params"]["have"] == 3)
        names = [p["name"] for p in link.param_list()["params"]]
        assert names == ["GPS1_TYPE", "RTL_ALTITUDE", "SCR_ENABLE"]
        assert "RTL_ALTITUDE,100\n" in link.param_file_text()
        # change one: read back from the FC
        r = link.set_param("rtl_altitude", 120)
        assert r["ok"] and r["value"] == 120 and r["old"] == 100, r
        assert fcsim.params["RTL_ALTITUDE"][0] == 120
        assert link.set_param("NO_SUCH", 1)["ok"] is False
        assert link.set_param("RTL_ALTITUDE", "x")["ok"] is False
        assert link.set_param("RTL_ALTITUDE", float("nan"))["ok"] is False
        r = link.set_param("SCR_ENABLE", 0)                                # the FC keeps 1
        assert r["ok"] is False and "did not take" in r["message"]
        # pre-arm checks: the FC's answer arrives as a message
        assert link.prearm()["ok"]
        assert wait(lambda: any("Compass" in t["text"] for t in link.snapshot()["texts"]))
        last = link.snapshot()["texts"][-1]["id"]
        assert link.snapshot(since=last)["texts"] == []
        # armed: no changes
        fcsim.armed = True
        assert wait(lambda: link.snapshot().get("armed") is True)
        r = link.set_param("RTL_ALTITUDE", 90)
        assert r["ok"] is False and "ARMED" in r["message"]
        assert fcsim.params["RTL_ALTITUDE"][0] == 120
    finally:
        link.stop()
        fcsim.stop.set()
    assert link.snapshot()["state"] == "idle"
    assert link.fetch_params()["ok"] is False and link.set_param("RTL_ALTITUDE", 1)["ok"] is False


def test_parameter_descriptions_are_flattened_and_cached(tmp_path):
    pdef = {"": {"FORMAT_VERSION": {"DisplayName": "Eeprom format version number", "ReadOnly": "True"}},
            "GPS": {"GPS1_TYPE": {"DisplayName": "GPS type", "Description": "GPS type",
                                  "RebootRequired": "True", "Values": {"14": "MAVLink"}, "Other": 1}}}
    flat = live.flatten_docs(pdef)
    assert flat["GPS1_TYPE"] == {"name": "GPS type", "desc": "GPS type", "reboot": "True",
                                 "values": {"14": "MAVLink"}}
    assert flat["FORMAT_VERSION"]["ro"] == "True"
    r = live.param_docs(str(tmp_path / "docs"))
    assert r["ok"] is False and r["docs"] == {}


def test_station_has_a_live_link_that_starts_idle(tmp_path):
    st = Station(library=str(tmp_path / "f"), projects=str(tmp_path / "p"))
    s = st.live.snapshot()
    assert s["state"] == "idle" and s["params"]["have"] == 0
    assert st.param_docs_dir.startswith(str(tmp_path))
