#!/usr/bin/env python3
"""Put the dog in a known pose, one servo at a time, before anything else runs.

    python home.py             one leg at a time, Enter between legs
    python home.py --dry       print the plan, touch no hardware
    python home.py --go        no prompts (only once you trust the trims)

The problem this solves
-----------------------
An MG995 cannot report where it is. PCA9685 readback is the pulse we SENT, not
a measurement, so "read the current angle" is not available at any price. But
each servo closes its own loop internally: command 90 and it drives itself to
90 and holds. So position is not discovered, it is ASSERTED - you command a
known pose and from that instant software and hardware agree.

main.py assumes that agreement at import time:

    current_angle = [90] * N

If a leg is really at 57, move_to_pose() interpolates from a 90 that was never
true and the first step hurls the leg across 33 degrees at full speed. That is
a stall against whatever is in the way - which is how this dog lost its gears.

So: home first, then walk. Homing makes the [90]*N assumption true instead of
hoping it already was.

The first move of each servo is a snap and cannot be smoothed - we are moving
from an unknown place, so there is nothing to interpolate from. What we CAN do
is bound it and spread it out: the lock limits in calibration.json cap the
whip at the fence width (~66 deg, not 180), and only one servo moves at a time,
so at worst one leg kicks while you are holding the dog. After that first
command every later move is interpolated and gentle.

Hold the dog with its feet OFF the ground before running this.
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

import estop

LEG = ["FL", "FR", "BL", "BR"]
ROLE = ["HIP", "UPP", "LOW"]

# Within a leg: knee, then thigh, then hip. The hip swings the whole leg
# sideways, so it moves last - by then the leg is already folded compact and
# sweeps the smallest arc.
ORDER = (2, 1, 0)

SETTLE = 0.45      # seconds to let a servo finish its snap before the next one
                   # ponytail: fixed delay, not a measurement - there is nothing
                   # to measure. Raise it if a leg is still moving when the next
                   # one starts.


def plan():
    """[(ch, target_angle)] in the order they will be driven.

    Pure - gait.stance() is the single source of truth for the home pose, so
    this cannot drift from what the gait expects to start from."""
    import gait
    st = gait.stance()
    return [(leg * 3 + r, int(st[leg * 3 + r])) for leg in range(4) for r in ORDER]


def home(interactive=True):
    import main as dog
    if estop.active():
        print("emergency stop is latched. Release it first:  python estop.py --clear")
        return 1

    steps = plan()
    print("Hold the dog. Feet OFF the ground.\n")

    for leg in range(4):
        if interactive:
            ans = input(f"[{LEG[leg]}] ready? Enter = go, s = skip, q = quit: ").strip().lower()
            if ans == "q":
                print("stopped. Homed legs keep their pose; the rest are untouched.")
                return 1
            if ans == "s":
                print(f"   {LEG[leg]} skipped - its current_angle is still a guess")
                continue

        for ch, target in [s for s in steps if s[0] // 3 == leg]:
            if estop.active():
                print("\n-> emergency stop latched, halting")
                return 1
            dog.set_servo(ch, target)
            dog.current_angle[ch] = target      # the point of the whole exercise
            print(f"   ch{ch:2d} {LEG[leg]}_{ROLE[ch % 3]:3s} -> {target}")
            time.sleep(SETTLE)

    print("\nhomed. current_angle now matches the hardware, so move_to_pose()")
    print("interpolates from a real position. Safe to start web_ui.py / gait.")
    return 0


def main(argv):
    if "--dry" in argv:
        print("would drive, in this order:")
        for ch, target in plan():
            print(f"   ch{ch:2d} {LEG[ch // 3]}_{ROLE[ch % 3]:3s} -> {target}")
        print("\nnothing was touched.")
        return 0
    import main as dog
    dog.setup(center=False)          # opens the board, moves nothing
    return home(interactive="--go" not in argv)


def _selfcheck():
    """Every servo is homed exactly once, to a value its own fence allows."""
    import calib
    cal = calib.load_calibration()["servos"]
    steps = plan()
    assert len(steps) == 12, f"expected 12 steps, got {len(steps)}"
    assert sorted(c for c, _ in steps) == list(range(12)), "a channel is missed or repeated"
    for ch, target in steps:
        c = cal[ch]
        assert c["min"] <= target <= c["max"], \
            f"ch{ch}: home target {target} outside its lock limits {c['min']}-{c['max']}"
    for leg in range(4):                       # hip must move last within a leg
        chs = [c for c, _ in steps if c // 3 == leg]
        assert chs[-1] % 3 == 0, f"{LEG[leg]}: hip is not the last joint moved"
    print("selfcheck OK - 12/12 channels, all inside their fences, hips last")


if __name__ == "__main__":
    if "--selfcheck" in sys.argv:
        _selfcheck()
    else:
        sys.exit(main(sys.argv[1:]))
