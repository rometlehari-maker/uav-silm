#!/usr/bin/env python3
"""Fly the SILM mission on the REAL flight controller running the
simulation-on-hardware firmware (after enter_sim.sh).

It runs the repository's own simulator test (onboard/tools/sitl_failsafe_test.py:
same mission builder, same grading) against the board through mavlink-routerd.
Arguments are passed through, e.g.  --fault none --wind 5
"""
import os
import sys

os.environ.setdefault("MAVLINK20", "1")
os.environ.setdefault("MAVLINK_DIALECT", "ardupilotmega")
ONBOARD = os.path.expanduser("~/onboard")
sys.path.insert(0, ONBOARD)
sys.path.insert(0, os.path.join(ONBOARD, "tools"))
import sitl_failsafe_test as T  # noqa: E402

if not os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), "state", "SIM_ACTIVE")):
    sys.exit("not in sim mode - run ./enter_sim.sh first")

fault = "jam"
if "--fault" in sys.argv:
    fault = sys.argv[len(sys.argv) - 1 - sys.argv[::-1].index("--fault") + 1]   # the last one wins (argparse)

_orig = T.Sitl.get_param


def get_param(self, name):
    v = _orig(self, name)
    if v is None and name == "SLM_ENABLE":
        if fault != "none":
            T.say("The GPS-loss script silm_gps_loss.lua is not on the flight controller "
                  "(it needs a microSD card). GPS-fault scenarios test that script, so only "
                  "--fault none can run now.")
            return None
        T.say("NOTE: silm_gps_loss.lua is not on the FC (no microSD card) - flying the "
              "normal-flight scenario, which does not use it.")
        return 0.0
    return v


T.Sitl.get_param = get_param

_orig_arm = T.Sitl.arm


def arm(self, timeout=120):
    # Without a mission at boot the FC switched to RTL, where Plane can't arm:
    # select AUTO first (the tool selects AUTO right after arming anyway).
    import time
    for _ in range(10):
        self.set_mode(T.MODE_AUTO)
        t0 = time.time()
        while time.time() - t0 < 1:
            self.recv(timeout=0.2)
        if self.mode() == T.MODE_AUTO:
            break
    return _orig_arm(self, timeout)


T.Sitl.arm = arm

if "--connect" not in sys.argv:
    sys.argv += ["--connect", "udpout:127.0.0.1:14550"]
if "--params" not in sys.argv:
    sys.argv += ["--params", os.path.join(ONBOARD, "link", "silm_flight.param")]
sys.exit(T.main())
