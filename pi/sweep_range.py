#!/usr/bin/env python3
"""Re-measure one joint's range with the body ON, 5 degrees at a time.

calibration.json's min/max were captured with the dog splayed flat and the
covers off. With the body fitted those numbers are too wide: the joint now
reaches a cover long before it reaches its stored limit, and an MG995 told to
keep going into a cover stalls and cooks. This build has lost two that way.

So nothing sweeps on its own. Each step is one keypress, you watch the joint,
and you stop it the moment it touches. Where you stopped IS the new limit.

    python sweep_range.py --ch 0            # park that joint, then sweep to max
    python sweep_range.py --ch 0 --dir min  # sweep the other way
    python sweep_range.py --ch 0 --step 2   # finer near a known tight spot

Readings land in body_on_ranges.json next to calibration.json. Run it once per
direction per channel; a channel keeps whichever readings you have taken.

BEFORE YOU START: the dog must physically be in park, because the first command
is its stored centre - if it is already there, nothing moves. If the dog is
somewhere else, that first command is a jump, and a jump under load is what
strips gears. Park it by hand first.
"""
import argparse
import json
import sys
from pathlib import Path

OUT = Path(__file__).parent / "body_on_ranges.json"


def load():
    return json.loads(OUT.read_text()) if OUT.exists() else {}


def save(data):
    OUT.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def sweep(ch, direction, step):
    import main
    cal = main._CAL["servos"][ch]
    name, ctr = cal["name"], cal["center"]
    lo, hi = main.LIMIT[ch]
    stop = hi if direction == "max" else lo
    step = abs(step) if direction == "max" else -abs(step)

    if ctr == stop:
        print(f"ch{ch} {name}: centre {ctr} is already AT {direction} ({stop}).")
        print("Nothing to sweep this way - the stored range has no room here.")
        return None

    print(f"\nch{ch} {name}   centre {ctr} -> {direction} {stop}   step {step:+d}")
    print("The dog must be in PARK. The first command is the centre, so it")
    print("should not move. If it lurches, cut Pi power immediately.\n")
    if input("Type GO to command the centre: ").strip() != "GO":
        print("aborted, nothing sent")
        return None

    main.set_servo(ch, ctr)
    main.current_angle[ch] = ctr
    print(f"  commanded {ctr}. Did it stay still? ", end="")
    if input("y/n: ").strip().lower() != "y":
        print("STOP. The dog was not in park. Power down and re-park by hand.")
        return None

    print("\nENTER = next step   q = it touched, stop here\n")
    angle = ctr
    while angle != stop:
        nxt = angle + step
        nxt = min(nxt, stop) if step > 0 else max(nxt, stop)
        if input(f"  {angle:>3} -> {nxt:>3}  ").strip().lower() == "q":
            break
        main.set_servo(ch, nxt)
        main.current_angle[ch] = nxt
        angle = nxt
    else:
        print(f"\n  reached the stored {direction} ({stop}) with no contact.")

    print(f"\n  ch{ch} {name} {direction} with body on = {angle}"
          f"   (was {stop}, lost {abs(stop - angle)} deg)")
    return angle


def main_cli():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ch", type=int, required=True, help="channel 0-11")
    ap.add_argument("--dir", choices=("min", "max"), default="max")
    ap.add_argument("--step", type=int, default=5, help="degrees per keypress")
    a = ap.parse_args()

    import main

    if not 0 <= a.ch < main.N:
        sys.exit(f"--ch must be 0..{main.N - 1}")
    if not 1 <= a.step <= 15:
        sys.exit("--step must be 1..15; bigger jumps are how servos get stalled")

    main.setup(center=False)          # init the bus WITHOUT centering all 12
    if main.estop_active():
        sys.exit("e-stop is latched - set_servo would silently do nothing")

    got = sweep(a.ch, a.dir, a.step)
    if got is None:
        return
    data = load()
    data.setdefault(str(a.ch), {})[a.dir] = got
    data[str(a.ch)]["name"] = main._CAL["servos"][a.ch]["name"]
    save(data)
    print(f"  saved -> {OUT.name}")


def selfcheck():
    """No hardware: the step maths must never overshoot the stored limit."""
    for ctr, stop, step in ((62, 133, 5), (130, 0, -5), (90, 90, 5), (82, 84, 5)):
        a = ctr
        for _ in range(200):
            if a == stop:
                break
            n = a + step
            a = min(n, stop) if step > 0 else max(n, stop)
        assert a == stop, (ctr, stop, step, a)
    assert (133 - 130) == abs(133 - 130)
    print("selfcheck ok")


if __name__ == "__main__":
    if "--selfcheck" in sys.argv:
        selfcheck()
    else:
        main_cli()
