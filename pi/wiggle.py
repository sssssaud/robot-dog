#!/usr/bin/env python3
"""Is there actually power on the servo rail? Watch one leg and find out.

    python wiggle.py            channel 0 (FL_HIP)
    python wiggle.py 4          any channel
    python wiggle.py 4 --wide   +/-30 deg instead of +/-15

Sweeps slowly around 90 - the middle of the range, so the horn is as far from
a mechanical stop as it can be - over and over until you press Ctrl+C. The
readback printed each pass is the COMMANDED pulse, not a measurement: if the
numbers march along while the leg sits still, the signal is fine and the V+
rail is dead. That is the whole point of the test.

Ctrl+C leaves the channel powered where it is. To go limp: python estop.py
"""
# Re-exec under the project venv. The servo and IMU libraries live there, not in
# the system python, so "python3 trim.py" would die on import with a message that
# points at uv rather than at the real mistake. Silently switching is friendlier
# than being right - and this is a tool reached for in a hurry, next to a robot.
import os as _os
import sys as _sys

_venv = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), ".venv", "bin", "python")
if _os.path.exists(_venv) and _os.path.realpath(_sys.executable) != _os.path.realpath(_venv):
    _os.execv(_venv, [_venv] + _sys.argv)
import sys
import time

import main as dog
import estop

LEG = ["FL", "FR", "BL", "BR"]
ROLE = ["HIP", "UPP", "LOW"]


def wiggle(ch, amp=15, period=2.0, hz=25):
    name = LEG[ch // 3] + "_" + ROLE[ch % 3]
    print(f"ch{ch} ({name}): sweeping 90 +/- {amp} deg. Ctrl+C to stop.\n")
    print("   WATCH THE LEG. Numbers moving + leg still = no servo power.\n")
    n, t0 = 0, time.time()
    try:
        while True:
            if estop.active():
                print("\n-> emergency stop latched, halting")
                return
            import math
            a = 90 + amp * math.sin(2 * math.pi * (time.time() - t0) / period)
            dog.set_servo(ch, a)
            time.sleep(1.0 / hz)
            n += 1
            if n % hz == 0:                      # once a second
                rb = dog.read_hardware_angles()[ch]
                print(f"   t={n//hz:2d}s  commanded={a:5.1f}  readback={rb}")
    except KeyboardInterrupt:
        print("\n-> stopped. Channel is still powered (holding position).")
        print("   'python estop.py' to cut PWM and go limp.")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    ch = int(args[0]) if args else 0
    if not 0 <= ch < 12:
        raise SystemExit("channel must be 0-11")
    dog.setup(center=False)          # reads the board, moves nothing
    estop.main(["--clear"])
    wiggle(ch, amp=30 if "--wide" in sys.argv else 15)
