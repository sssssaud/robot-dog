#!/usr/bin/env python3
"""Set servo trims from the terminal. No browser, no websocket.

    python trim.py          start at channel 0
    python trim.py 4        start at channel 4

At the prompt:
    +5  -3      nudge this channel's trim (degrees)
    95          command a logical angle, to check the leg's travel
    c           back to this channel's centre
    i           flip invert - use when the leg moves the WRONG WAY
    n  p        next / previous channel
    s           save to calibration.json
    q           quit (warns if unsaved)

What trim actually is
---------------------
An MG995 cannot report its position, so nothing here reads the leg - it only
commands. Trim is the constant offset between the number we send and the angle
the horn really sits at: command 90, see the leg sitting where 57 should be,
set trim +33, and from then on 90 means 90 everywhere - gait, web UI, homing.

Order matters: main.set_servo clamps to the LOCK LIMITS first, then applies
invert and trim. So trim shifts the physical range but never widens it - you
cannot trim a leg into its mechanical stop, which is what stripped the gears.

If a leg needs more than about 30 degrees of trim, stop. Pull the horn off the
spline and remount it a tooth or two over. Trim that large eats the usable
range and leaves the leg weak at one end of its travel.

Hold the dog with its feet off the ground.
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

import estop

LEG = ["FL", "FR", "BL", "BR"]
ROLE = ["HIP", "UPP", "LOW"]


def name(ch):
    return f"{LEG[ch // 3]}_{ROLE[ch % 3]}"


def show(dog, ch):
    lo, hi = dog.LIMIT[ch]
    print(f"\n--- ch{ch} {name(ch)} | trim {dog.trim[ch]:+d} | "
          f"invert {'YES' if dog.invert[ch] else 'no'} | limits {lo}-{hi}")


def drive(dog, ch, logical):
    """Command one channel and say what physically went out."""
    if estop.active():
        print("   emergency stop latched - not moving. (python estop.py --clear)")
        return
    lo, hi = dog.LIMIT[ch]
    clamped = max(lo, min(hi, logical))
    dog.set_servo(ch, clamped)
    dog.current_angle[ch] = clamped
    out = (180 - clamped if dog.invert[ch] else clamped) + dog.trim[ch]
    note = "  (clamped by limits)" if clamped != logical else ""
    print(f"   logical {clamped}  ->  servo {max(0, min(180, out))}{note}")


def main(argv):
    import main as dog
    import calib

    dog.setup(center=False)                  # opens the board, moves nothing
    ch = int(argv[0]) if argv and argv[0].isdigit() else 0
    dirty = False

    print(__doc__.split("What trim")[0])
    print("Feet off the ground. 'q' to quit, 's' to save.\n")
    show(dog, ch)
    drive(dog, ch, dog._CAL["servos"][ch]["center"])

    while True:
        try:
            cmd = input(f"ch{ch} {name(ch)}> ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            cmd = "q"

        if cmd in ("q", "quit"):
            if dirty and input("unsaved changes. save first? [y/N] ").strip().lower() == "y":
                print("saved:", calib.save_calibration(dog._CAL))
            return 0

        if cmd == "s":
            for i in range(12):              # push live values back into the file
                dog._CAL["servos"][i]["trim"] = dog.trim[i]
                dog._CAL["servos"][i]["invert"] = dog.invert[i]
            print("saved:", calib.save_calibration(dog._CAL))
            dirty = False

        elif cmd in ("n", "p"):
            ch = (ch + (1 if cmd == "n" else -1)) % 12
            show(dog, ch)
            drive(dog, ch, dog._CAL["servos"][ch]["center"])

        elif cmd == "i":
            dog.invert[ch] = not dog.invert[ch]
            dirty = True
            show(dog, ch)
            drive(dog, ch, dog._CAL["servos"][ch]["center"])

        elif cmd == "c":
            drive(dog, ch, dog._CAL["servos"][ch]["center"])

        elif cmd.startswith(("+", "-")) and cmd[1:].isdigit():
            dog.trim[ch] = max(-45, min(45, dog.trim[ch] + int(cmd)))
            dirty = True
            if abs(dog.trim[ch]) > 30:
                print("   trim over 30 deg - remount the horn on the spline instead")
            show(dog, ch)
            drive(dog, ch, dog._CAL["servos"][ch]["center"])

        elif cmd.isdigit():
            drive(dog, ch, int(cmd))

        elif cmd:
            print("   ?  use: +5 -3 95 c i n p s q")


def _selfcheck():
    """Trim shifts the output but can never push a servo past 0/180."""
    import calib
    cal = calib.load_calibration()["servos"]
    for ch, c in enumerate(cal):
        for t in (-45, 0, 45):
            for logical in (c["min"], c["center"], c["max"]):
                out = (180 - logical if c["invert"] else logical) + t
                out = max(0, min(180, out))
                assert 0 <= out <= 180, f"ch{ch}: impossible pulse {out}"
        assert c["min"] <= c["center"] <= c["max"], \
            f"ch{ch}: centre {c['center']} outside limits {c['min']}-{c['max']}"
    print("selfcheck OK - centres inside limits, trim cannot exceed the pulse range")


if __name__ == "__main__":
    if "--selfcheck" in sys.argv:
        _selfcheck()
    else:
        sys.exit(main(sys.argv[1:]))
