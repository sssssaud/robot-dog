#!/usr/bin/env python3
"""Write lock-limits into calibration.json, derived from the gait itself.

    python set_limits.py            show what would change, write nothing
    python set_limits.py --apply    write it (backs up first)
    python set_limits.py --margin 20 --apply

Why this exists: shipped calibration.json had every channel at 0-180, which is
no protection at all. A limit of 180 lets a bad pose drive the horn into its
mechanical stop, where the servo stalls at full current and shears the nylon
gears - which is exactly how this dog lost its servos before.

The safe range is not a guess: gait.crawl_frames() is a pure function, so we
ask it for every angle it will ever command and fence that range with a margin.
Anything outside is a bug, and set_servo() clamps it instead of breaking teeth.

MARGIN is the calibration knob. Too tight and trims//new poses hit the fence;
too loose and the fence stops protecting. 15 deg keeps ~45 deg clear of the
0/180 stops on this gait.
"""
import sys

import calib

MARGIN = 15.0
LEG = ["FL", "FR", "BL", "BR"]
ROLE = ["HIP", "UPP", "LOW"]


def gait_span():
    """(min, max) actually commanded per channel, straight from the gait."""
    import gait
    lo, hi = [999.0] * 12, [-999.0] * 12
    for _tag, pose in gait.crawl_frames():
        for ch, a in enumerate(pose):
            lo[ch], hi[ch] = min(lo[ch], a), max(hi[ch], a)
    for ch in range(12):                      # stance must fit too
        a = gait.stance()[ch]
        lo[ch], hi[ch] = min(lo[ch], a), max(hi[ch], a)
    return lo, hi


def proposed(margin=MARGIN):
    lo, hi = gait_span()
    return [(max(0, int(lo[c] - margin)), min(180, int(hi[c] + margin)))
            for c in range(12)]


def main(argv):
    margin = MARGIN
    if "--margin" in argv:
        margin = float(argv[argv.index("--margin") + 1])

    cal = calib.load_calibration()
    new = proposed(margin)

    print(f"margin {margin:.0f} deg\n")
    print("ch  name      now        ->  new        clearance to stop")
    changed = 0
    for ch, (lo, hi) in enumerate(new):
        c = cal["servos"][ch]
        mark = "" if (c["min"], c["max"]) == (lo, hi) else "  *"
        changed += bool(mark)
        print(f"{ch:2d}  {LEG[ch//3]}_{ROLE[ch%3]:3s}  "
              f"{c['min']:3d}-{c['max']:3d}    ->  {lo:3d}-{hi:3d}"
              f"      {lo} below / {180-hi} above{mark}")

    if "--apply" not in argv:
        print(f"\n{changed} channel(s) would change. Re-run with --apply to write.")
        return 0

    calib.save_calibration(cal, calib.PATH + ".bak")
    for ch, (lo, hi) in enumerate(new):
        cal["servos"][ch]["min"], cal["servos"][ch]["max"] = lo, hi
    calib.save_calibration(cal)
    print(f"\nwritten to {calib.PATH}  (backup: {calib.PATH}.bak)")
    print("takes effect on the next start of web_ui.py / calibrate.py")
    return 0


def _selfcheck():
    """The fence must contain the gait, and stay clear of both stops."""
    import gait
    lo, hi = gait_span()
    for ch, (l, h) in enumerate(proposed()):
        assert l <= lo[ch] and hi[ch] <= h, f"ch{ch}: fence excludes a real pose"
        assert 0 < l and h < 180, f"ch{ch}: fence touches a mechanical stop"
        assert h - l < 120, f"ch{ch}: fence too wide to protect anything"
    print("selfcheck OK - fence contains every gait pose, clear of both stops")


if __name__ == "__main__":
    if "--selfcheck" in sys.argv:
        _selfcheck()
    else:
        sys.exit(main(sys.argv[1:]))
