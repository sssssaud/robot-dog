#!/usr/bin/env python3
"""Watch the I2C bus live, so a loose wire announces itself.

    python bus.py           scan forever, print only when something CHANGES
    python bus.py --all     print every scan, even when nothing changes

How to use it: start this, then wiggle ONE connector at a time - SDA, SCL, GND,
VCC, then the servo power leads. The moment the line changes, the wire in your
hand is the bad one. Watching a number blink is far faster than re-seating six
connectors and hoping.

Expected on a healthy bus:
    0x40   PCA9685, the servo driver
    0x28   BNO08x IMU        (note: main.py looks for it at 0x4B)

A device that appears and disappears between scans is not a software fault. The
address either ACKs or it does not - there is no halfway in the protocol - so
flicker means the electrical connection itself is marginal: a loose DuPont pin,
a cold solder joint, a shared ground that only sometimes conducts, or a VCC
sagging when the servos pull current.

POWER THE SERVOS DOWN before touching any wiring.
"""
import sys
import time

import os as _os
import sys as _sys

_venv = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), ".venv", "bin", "python")
if _os.path.exists(_venv) and _os.path.realpath(_sys.executable) != _os.path.realpath(_venv):
    _os.execv(_venv, [_venv] + _sys.argv)

KNOWN = {0x40: "PCA9685 servo driver", 0x28: "BNO08x IMU", 0x4B: "IMU (main.py expects here)",
         0x3C: "OLED", 0x3D: "OLED"}


def scan(i2c):
    """Addresses currently ACKing. Bus errors count as 'nothing', which is the
    honest reading - an unusable bus and an empty one look the same to us."""
    try:
        while not i2c.try_lock():
            pass
        try:
            return set(i2c.scan())
        finally:
            i2c.unlock()
    except Exception:
        return set()


def fmt(addrs):
    if not addrs:
        return "-- BUS DEAD --"
    return "  ".join("0x%02x" % a for a in sorted(addrs))


def main(argv):
    import board, busio
    i2c = busio.I2C(board.SCL, board.SDA)

    print(__doc__.split("Expected")[0])
    print("Ctrl+C to stop.\n")
    print("   time    devices                  note")

    last, drops, n, t0 = None, 0, 0, time.time()
    try:
        while True:
            now = scan(i2c)
            n += 1
            changed = now != last
            if changed and last is not None:
                gone = last - now
                came = now - last
                bits = []
                if gone:
                    bits.append("LOST " + " ".join("0x%02x" % a for a in sorted(gone)))
                if came:
                    bits.append("back " + " ".join("0x%02x" % a for a in sorted(came)))
                note = "  <-- " + ", ".join(bits)
                drops += bool(gone)
            else:
                note = ""
            if changed or "--all" in argv:
                print(f"  {time.time()-t0:6.1f}s  {fmt(now):24s}{note}")
            last = now
            time.sleep(0.25)
    except KeyboardInterrupt:
        # A bus that was dead for every scan has no transitions, so counting
        # dropouts alone would call it "stable" - technically true, useless, and
        # exactly the moment you must not be reassured.
        if not last:
            stable = "BUS DEAD - nothing is reachable"
        elif drops:
            stable = f"UNSTABLE - {drops} dropout(s)"
        else:
            stable = "STABLE"
        print(f"\n{n} scans in {time.time()-t0:.0f}s: {stable}")
        if last:
            for a in sorted(last):
                print(f"   0x{a:02x}  {KNOWN.get(a, 'unknown device')}")
        for a, what in KNOWN.items():
            if a in (0x3C, 0x3D, 0x4B):
                continue
            if last is not None and a not in last:
                print(f"   0x{a:02x}  MISSING - {what}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
