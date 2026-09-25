#!/usr/bin/env python3
"""
gait.py - static crawl walk for RoboDog (Pi + PCA9685).

Port of the verified firmware gait. It is a *static* walk: never more than one
foot leaves the ground, so it needs no balance feedback - the three planted
feet always form a support triangle under the body.

Logical angles only; main.set_servo() applies invert + trim per channel.

    ./.venv/bin/python gait.py --dry             # no hardware: print + self-check
    ./.venv/bin/python gait.py --steps 1         # ONE cycle on the real dog
    ./.venv/bin/python gait.py --steps 4 --back
    ./.venv/bin/python gait.py --turn left

Tune without editing code: drop a gait.json next to this file, e.g.
    {"stepLen": 22, "lift": 30, "roll": 12, "standKnee": 14, "tPhase": 0.25}
"""

import argparse
import json
import threading
import time
import sys
from pathlib import Path

HERE = Path(__file__).parent

# channel map, straight out of calibration.json / main.py
#            HIP  UPP  LOW      (= roll, pitch, knee)
LEG_CH = {
    0: (0, 1, 2),      # FL
    1: (3, 4, 5),      # FR
    2: (6, 7, 8),      # BL
    3: (9, 10, 11),    # BR
}
NAME = {0: "FL", 1: "FR", 2: "BL", 3: "BR"}

# one leg at a time, diagonally alternating: FL -> BR -> FR -> BL
CRAWL_ORDER = (0, 3, 1, 2)

# Lean sign per side. Combined with invert[] on the right-hand channels this
# tips the body toward one side instead of splaying both legs outward.
LEFT_LEGS = (0, 2)

ANGLE_MIN, ANGLE_MAX = 20.0, 160.0

# Per-channel neutral: the logical angle at which that joint sits in the
# standing pose. It is NOT 90 - every channel has its own, decided by where
# its horn happened to be fitted. That angle is calibration.json's "center":
# centre IS the standing pose for this dog, so there is no second file to keep
# in sync. Re-centre a leg in the calibrate UI, hit save, and the gait sees it.
NEUTRAL = [90.0] * 12
LIMIT = [(ANGLE_MIN, ANGLE_MAX)] * 12
MEASURED = False
_cal_f = HERE / "calibration.json"


def reload_pose():
    """Neutrals and per-channel travel limits, both from calibration.json.

    gait.py cannot import main to reach main.LIMIT: main exits at import when
    the adafruit libs are absent, which is every machine that is not the Pi,
    and --dry has to work there.
    """
    global MEASURED
    if _cal_f.exists():
        for c in json.loads(_cal_f.read_text())["servos"]:
            NEUTRAL[c["ch"]] = float(c["center"])
            LIMIT[c["ch"]] = (float(c["min"]), float(c["max"]))
        MEASURED = True
    return NEUTRAL

G = {
    "stepLen":   18.0,   # deg of hip swing per step
    "lift":      28.0,   # deg of knee lift to clear the ground
    "roll":      10.0,   # deg of body lean before a leg lifts
    "standPitch": 0.0,
    "standKnee": 10.0,   # slight crouch; 0 = locked straight
    "tPhase":     0.22,  # seconds per sub-move
    # Which way a rising logical angle swings that thigh, per leg [FL,FR,BL,BR].
    # Depends on the servo's invert flag AND on which way its horn was fitted,
    # so it cannot be derived - it is measured once by watching the dog. Get one
    # leg wrong and it fights the other three: the gait runs clean and the dog
    # walks in place.
    "swingSign": [1, 1, 1, 1],
}
_cfg = HERE / "gait.json"


def reload_cfg():
    """Re-read gait.json so tuning takes effect without a restart."""
    if _cfg.exists():
        G.update(json.loads(_cfg.read_text()))
    return G


reload_cfg()
reload_pose()


def lean_for(leg):
    return -1 if leg in LEFT_LEGS else +1


def set_leg(pose, leg, roll, pitch, knee):
    hip, upp, low = LEG_CH[leg]
    pose[hip] = _clamp(NEUTRAL[hip] + roll, hip)
    pose[upp] = _clamp(NEUTRAL[upp] + pitch, upp)
    pose[low] = _clamp(NEUTRAL[low] + knee, low)


def _clamp(a, ch):
    lo, hi = LIMIT[ch]
    return max(lo, min(hi, a))


def stance():
    pose = list(NEUTRAL)
    for leg in range(4):
        set_leg(pose, leg, 0.0, G["standPitch"], G["standKnee"])
    return pose


def feet_up(pose):
    """Legs whose knee is lifted clear of the stance crouch."""
    return [leg for leg in range(4)
            if pose[LEG_CH[leg][2]] < NEUTRAL[LEG_CH[leg][2]] + G["standKnee"] - 1e-9]


def crawl_frames(direction=+1, turn=False):
    """Build one full cycle as a list of (tag, 12-angle pose)."""
    pose = stance()
    out = []

    def emit(tag):
        out.append((tag, list(pose)))

    for leg in CRAWL_ORDER:
        # a turn walks the left legs backward and the right legs forward
        d = -direction if (turn and leg in LEFT_LEGS) else direction
        step = G["stepLen"] * d * G["swingSign"][leg]
        ln = lean_for(leg) * G["roll"]

        # 1. shift weight off the leg that is about to move. All four hips get
        #    the SAME logical angle; invert[] on the right-hand channels turns
        #    that into one body-wide lean away from the leg about to lift.
        for L in range(4):
            ch = LEG_CH[L][0]
            pose[ch] = _clamp(NEUTRAL[ch] + ln, ch)
        emit(f"{NAME[leg]}-shift")

        # 2. lift  3. swing  4. place
        set_leg(pose, leg, ln, G["standPitch"], G["standKnee"] - G["lift"])
        emit(f"{NAME[leg]}-lift")
        set_leg(pose, leg, ln, G["standPitch"] + step, G["standKnee"] - G["lift"])
        emit(f"{NAME[leg]}-swing")
        set_leg(pose, leg, ln, G["standPitch"] + step, G["standKnee"])
        emit(f"{NAME[leg]}-place")

    # 5. all four feet planted: sweep every hip back to stance. The feet cannot
    #    slide, so this is what actually drags the body forward.
    for L in range(4):
        set_leg(pose, L, 0.0, G["standPitch"], G["standKnee"])
    emit("body-pull")
    return out


# ---------------------------------------------------------------- self-check

def check():
    """Assert the static-walk invariants. No hardware needed."""
    fails = []
    if not MEASURED:
        print("  WARN calibration.json missing - neutrals are the 90 placeholder,")
        print("       so these frames describe no pose the dog can hold.\n")
    for label, frames in (
        ("crawl fwd",  crawl_frames(+1)),
        ("crawl back", crawl_frames(-1)),
        ("turn left",  crawl_frames(+1, turn=True)),
        ("turn right", crawl_frames(-1, turn=True)),
    ):
        worst = max(len(feet_up(p)) for _, p in frames)
        if worst > 1:
            fails.append(f"{label}: {worst} feet off the ground at once")

        for tag, p in frames:
            bad = [i for i, a in enumerate(p) if not LIMIT[i][0] <= a <= LIMIT[i][1]]
            if bad:
                fails.append(f"{label}/{tag}: channels {bad} out of range")

        if frames[-1][1] != stance():
            fails.append(f"{label}: cycle does not close back to stance")

        for tag, p in frames:
            if not tag.endswith("-shift"):
                continue
            # each hip leans by the same OFFSET; the absolute angles differ
            # because each channel has its own neutral
            offs = [p[LEG_CH[L][0]] - NEUTRAL[LEG_CH[L][0]] for L in range(4)]
            if len(set(round(o, 6) for o in offs)) != 1:
                fails.append(f"{label}/{tag}: hips splayed {offs}, not one lean")
            hips = [NEUTRAL[LEG_CH[0][0]] + offs[0]]
            L0 = [L for L in range(4) if NAME[L] == tag.split("-")[0]][0]
            ch0 = LEG_CH[0][0]
            want = _clamp(NEUTRAL[ch0] + lean_for(L0) * G["roll"], ch0)
            if hips[0] != want:
                fails.append(f"{label}/{tag}: lean {hips[0]} should be {want}")

        leans = [p[LEG_CH[0][0]] for t, p in frames if t.endswith("-shift")]
        if len(set(leans)) < 2:
            fails.append(f"{label}: lean never shifts ({leans})")

        stepped = {n.split("-")[0] for n, _ in frames if n.endswith("-swing")}
        if stepped != set(NAME.values()):
            fails.append(f"{label}: only {sorted(stepped)} stepped")

        print(f"  ok   {label:11s} frames={len(frames):3d}  max_feet_up={worst}")

    # Forward progress: before the body-pull every thigh must have advanced, each
    # measured in ITS OWN swing direction. Without the swingSign term a leg whose
    # horn runs backwards reads as a regression, and - the case that actually bit
    # us - a leg clamped flat against a limit reads as fine while contributing no
    # travel at all. Both end the same way: the dog walks on the spot.
    pre = crawl_frames(+1)[-2][1]
    stalled = []
    for L in range(4):
        ch = LEG_CH[L][1]
        base = NEUTRAL[ch] + G["standPitch"]
        if (pre[ch] - base) * G["swingSign"][L] <= 0:
            stalled.append(f"{NAME[L]}({pre[ch]:g} from {base:g}, "
                           f"sign {G['swingSign'][L]:+d})")
    if stalled:
        fails.append("hips with no forward travel: " + ", ".join(stalled))
    else:
        print("  ok   all four hips advanced before body-pull: "
              + " ".join(f"{NAME[L]}{pre[LEG_CH[L][1]] - NEUTRAL[LEG_CH[L][1]] - G['standPitch']:+g}"
                         for L in range(4)))

    print(f"\nFAILURES: {len(fails)}")
    for f in fails:
        print("  FAIL", f)
    return not fails


def headroom():
    """Print what is pinning each gait parameter, and by how much.

    Every tunable is bounded by whichever channel runs out of travel first, and
    with these horns that is nearly always a channel whose centre got fitted at
    the end of its range instead of the middle. Naming the binding channel turns
    "re-seat the horns" from a vague chore into a short, targeted list.
    """
    sp, sg = G["standPitch"], G["swingSign"]
    rows = []

    # stepLen: each thigh swings from ctr+standPitch in its own direction.
    lim = []
    for L in range(4):
        ch = LEG_CH[L][1]
        lo, hi = LIMIT[ch]
        base = NEUTRAL[ch] + sp
        lim.append(((hi - base) if sg[L] > 0 else (base - lo), ch, NAME[L]))
    rows.append(("stepLen", G["stepLen"], min(lim)))

    # roll: every hip takes ctr +/- roll, so the tighter side binds.
    lim = [(min(LIMIT[LEG_CH[L][0]][1] - NEUTRAL[LEG_CH[L][0]],
                NEUTRAL[LEG_CH[L][0]] - LIMIT[LEG_CH[L][0]][0]),
            LEG_CH[L][0], NAME[L]) for L in range(4)]
    rows.append(("roll", G["roll"], min(lim)))

    # standKnee raises the knee off its centre; lift drops it from there.
    lim = [(LIMIT[LEG_CH[L][2]][1] - NEUTRAL[LEG_CH[L][2]], LEG_CH[L][2], NAME[L])
           for L in range(4)]
    rows.append(("standKnee", G["standKnee"], min(lim)))
    lim = [(NEUTRAL[LEG_CH[L][2]] + G["standKnee"] - LIMIT[LEG_CH[L][2]][0],
            LEG_CH[L][2], NAME[L]) for L in range(4)]
    rows.append(("lift", G["lift"], min(lim)))

    print(f"  {'param':<10} {'now':>6} {'max':>6}   pinned by")
    for name, now, (room, ch, leg) in rows:
        flag = "  <-- MAXED" if now >= room - 1e-9 else ""
        print(f"  {name:<10} {now:>6g} {room:>6g}   ch{ch} {leg}"
              f" (ctr {NEUTRAL[ch]:g} in {LIMIT[ch][0]:g}-{LIMIT[ch][1]:g}){flag}")
    print("\n  A channel whose ctr sits ON a limit has zero travel that way.")
    print("  Re-seat that horn so standing lands mid-range and the cap lifts.")


# ---------------------------------------------------------------- live drive

ABORT = threading.Event()   # set it to cut a walk short; walk() still ends in stance


def walk(dog, steps=3, direction=+1, turn=False, settle=1.5, log=print):
    """Drive an already-set-up dog module. Always ends back in stance."""
    reload_cfg()
    ABORT.clear()
    frames = crawl_frames(direction, turn)
    if settle:
        log(f"easing to stance ({settle}s)")
        dog.move_to_pose(stance(), duration_s=settle, steps=45)
    try:
        stopped = lambda: ABORT.is_set() or getattr(dog, "estop_active", bool)()
        for n in range(steps):
            if stopped():
                log("aborted")
                break
            log(f"--- cycle {n + 1}/{steps}")
            for tag, pose in frames:
                if stopped():
                    break
                dog.move_to_pose(pose, duration_s=G["tPhase"], steps=12)
    except KeyboardInterrupt:
        log("interrupted")
    finally:
        # never leave a leg in the air
        log("returning to stance")
        dog.move_to_pose(stance(), duration_s=1.0, steps=30)


def stand(seconds=10.0):
    """Hold the walking stance for a bounded time, then cut PWM.

    Bounded on purpose. These servos report nothing back, so a knee holding the
    body up at an angle it has no torque for draws stall current the whole time
    it is energised - that is what cooked ch8 and ch11. Standing is a timed
    pose, never a state the dog is left sitting in.
    """
    import main as dog
    dog.setup(center=False)
    reload_cfg()
    print(f"easing to stance, holding {seconds:.0f}s, then going limp")
    try:
        dog.move_to_pose(stance(), duration_s=1.5, steps=45)
        time.sleep(seconds)
    except KeyboardInterrupt:
        print("interrupted")
    finally:
        _shutdown(dog)


def _shutdown(dog):
    """Leave nothing energised. The PCA9685 repeats its last pulse forever, so
    a joint that cannot reach its commanded angle keeps pushing against its own
    stop until someone pulls the power. Every one-shot entry point ends here."""
    try:
        dog.relax()
    except Exception as e:
        print("!! relax failed - CUT THE PSU:", e)


def run(steps, direction=+1, turn=False):
    import main as dog
    # center=False: dog already stands in the calibrated stance. setup()'s
    # default centering drives all 12 servos to 90 and scrambles it. walk()
    # eases into stance itself, so the centering pass buys nothing anyway.
    dog.setup(center=False)
    print("hold the dog until it is steady")
    try:
        walk(dog, steps, direction, turn)
    finally:
        _shutdown(dog)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry", action="store_true", help="no hardware: print frames + self-check")
    ap.add_argument("--steps", type=int, default=1, help="crawl cycles to walk")
    ap.add_argument("--back", action="store_true", help="walk backward")
    ap.add_argument("--turn", choices=("left", "right"), help="turn in place")
    ap.add_argument("--stand", type=float, metavar="SEC", nargs="?", const=10.0,
                    help="hold the walking stance SEC seconds (default 10), then go limp")
    ap.add_argument("--headroom", action="store_true",
                    help="show what is pinning each gait parameter, then exit")
    a = ap.parse_args()

    direction = -1 if a.back else +1
    turn = a.turn is not None
    if a.turn == "right":
        direction = -1

    if a.dry:
        print("gait params:", G, "\n")
        for tag, pose in crawl_frames(direction, turn):
            up = feet_up(pose)
            cells = " ".join(f"{v:5.0f}" for v in pose)
            print(f"  {tag:12s} [{cells}]  up={[NAME[l] for l in up]}")
        print()
        sys.exit(0 if check() else 1)

    if a.headroom:
        print("gait params:", G, "\n")
        headroom()
        return

    if a.stand is not None:
        stand(a.stand)
        return

    run(a.steps, direction, turn)


if __name__ == "__main__":
    main()
