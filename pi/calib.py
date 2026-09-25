#!/usr/bin/env python3
"""
calib.py  -  shared servo-calibration storage for RoboDog.

Holds per-servo:  name, trim (deg offset), invert (mirror), and the
LOCK LIMITS  min/max  -> the servo is never commanded outside [min, max].

Used by both calibrate.py (the web tool that writes it) and main.py (reads it).
File: calibration.json  (lives next to this module).
"""

import json
import os

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "calibration.json")

CHANNEL_NAMES = ["FL_HIP", "FL_UPP", "FL_LOW", "FR_HIP", "FR_UPP", "FR_LOW",
                 "BL_HIP", "BL_UPP", "BL_LOW", "BR_HIP", "BR_UPP", "BR_LOW"]

DEFAULT_INVERT = [False, False, False, True, True, True,
                  False, False, False, True, True, True]


def default_calibration():
    return {"servos": [
        {"ch": i, "name": CHANNEL_NAMES[i], "trim": 0,
         "invert": DEFAULT_INVERT[i], "min": 0, "max": 180, "center": 90}
        for i in range(12)
    ]}


def _clean(servo, i):
    d = {"ch": i, "name": CHANNEL_NAMES[i], "trim": 0,
         "invert": DEFAULT_INVERT[i], "min": 0, "max": 180, "center": 90}
    d.update({k: servo[k] for k in d if k in servo})
    # sanitise
    # a horn is at most a few splines out; beyond this something else is wrong
    d["trim"] = max(-45, min(45, int(d["trim"])))
    d["invert"] = bool(d["invert"])
    lo = max(0, min(180, int(d["min"])))
    hi = max(0, min(180, int(d["max"])))
    d["min"], d["max"] = min(lo, hi), max(lo, hi)     # keep min<=max
    d["center"] = max(d["min"], min(d["max"], int(d["center"])))
    d["ch"] = i
    return d


def load_calibration(path=PATH):
    """Always returns a valid 12-servo calibration (falls back to defaults)."""
    try:
        with open(path) as f:
            data = json.load(f)
        servos = data.get("servos", [])
        out = []
        for i in range(12):
            out.append(_clean(servos[i] if i < len(servos) else {}, i))
        return {"servos": out}
    except Exception:
        return default_calibration()


def save_calibration(cal, path=PATH):
    cal = {"servos": [_clean(cal["servos"][i], i) for i in range(12)]}
    with open(path, "w") as f:
        json.dump(cal, f, indent=2)
    return path