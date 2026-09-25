#!/usr/bin/env python3
"""Self-check: calibration.json must actually reach the servo.

    python3 test_calibration.py

Guards the bug this was written for - calibration.json existed but main.py
ignored it, so every trim you saved did nothing.
"""
import json
import sys
import types

# main.py needs the Pi's adafruit stack at import time. Stub it so this check
# runs on a laptop too - none of it is touched: set_servo writes to a fake kit.
for name in ("board", "busio", "adafruit_servokit"):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.modules["adafruit_servokit"].ServoKit = object

import main
import calib


class _FakeServo:
    def __init__(self): self.angle = None


class _FakeKit:
    def __init__(self): self.servo = [_FakeServo() for _ in range(12)]


def _drive(ch, logical):
    main.kit = _FakeKit()
    main.set_servo(ch, logical)
    return main.kit.servo[ch].angle


def _expected(ch, logical, cal):
    """calibrate.py:apply_servo - the tool that WRITES calibration.json."""
    c = cal["servos"][ch]
    a = max(c["min"], min(c["max"], int(logical)))
    out = 180 - a if c["invert"] else a
    return max(0, min(180, out + c["trim"]))


def main_check():
    cal = calib.load_calibration()
    main.reload_calibration()

    # 1. set_servo agrees with calibrate.py across the whole usable range
    n = 0
    for ch in range(12):
        for logical in range(0, 181, 5):
            got, want = _drive(ch, logical), _expected(ch, logical, cal)
            assert got == want, f"ch{ch} logical={logical}: got {got}, want {want}"
            n += 1
    print(f"  set_servo matches calibrate.py on {n} (channel, angle) pairs")

    # 2. a trim change actually moves the commanded pulse
    saved = json.load(open(calib.PATH))
    try:
        probe = dict(saved)
        probe["servos"] = [dict(s) for s in saved["servos"]]
        probe["servos"][2]["trim"] = 0          # measure from a known zero
        calib.save_calibration(probe)
        main.reload_calibration()
        base = _drive(2, 90)
        probe["servos"][2]["trim"] = 10
        calib.save_calibration(probe)
        main.reload_calibration()
        after = _drive(2, 90)
        assert after == base + 10, f"trim ignored: {base} -> {after}"
        print(f"  trim +10 on ch2 moved the command {base} -> {after}")
    finally:
        calib.save_calibration(saved)
        main.reload_calibration()

    # 3. lock limits are honoured, and cover the gait's real range
    import gait
    poses = [gait.stance()]
    for d in [(+1, False), (-1, False), (+1, True), (-1, True)]:
        poses += [p for _, p in gait.crawl_frames(*d)]
    for ch in range(12):
        lo, hi = main.LIMIT[ch]
        need_lo = min(p[ch] for p in poses)
        need_hi = max(p[ch] for p in poses)
        assert lo <= need_lo and hi >= need_hi, \
            f"ch{ch} limits [{lo},{hi}] clip the gait's [{need_lo:.0f},{need_hi:.0f}]"
    print("  lock limits cover every pose the gait commands")

    print("\nOK - calibration.json reaches the servos")


if __name__ == "__main__":
    main_check()
