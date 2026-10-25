"""Hold the body level on a sloped or uneven surface, by foot height.

main.py's old balance() drives the HIPS for roll. That cannot work on this dog
any more: ch0 FL_HIP and ch6 BL_HIP both have their ctr sitting on their max,
so there is zero hip travel (`gait.py --headroom` reports roll max 0). It is
also built on the stale "90 is neutral" mapping.

This drives foot HEIGHT per leg instead, which the IK already solves for.

Two calibrations are required before it will run, both for measured reasons:

  --zero       The IMU reads a tilt on a flat floor (+1.00 roll, -0.68 pitch
               when measured). Balancing to a raw zero would lean the dog by
               exactly that much.

  --calib-axes The IMU board is NOT aligned with the dog. Raising one side of
               the dog moved BOTH sensor axes by similar amounts, when a purely
               lateral tilt should land on one. Guessing a rotation from a book
               under one side gave 131 deg one try and 114 deg the next, and
               flipping signs on top of a wrong frame just moved the failure
               around: roll converged while pitch diverged, then the reverse.
               So the dog tilts ITSELF by a known amount, on a flat floor, and
               the full 2x2 mapping is measured. No signs are guessed.

Body-frame convention: +roll = left side up, +pitch = front up.
"""
import argparse
import json
import math
import os
import time

import main as dog
import gait

ZERO_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "imu_zero.json")

# Hip mount positions from the URDF, mm. x: + is forward. y: + is left.
LEG_XY = {0: (+91.7, +53.55),    # FL
          1: (+91.7, -53.55),    # FR
          2: (-91.7, +53.55),    # BL
          3: (-91.7, -53.55)}    # BR

LATERAL = 2 * 53.55      # mm between left and right feet
FOREAFT = 2 * 91.7       # mm between front and rear feet

DEADBAND = 1.5      # deg - the standing noise floor measured 0.13 / 0.03
MAX_CORR = 25.0     # mm - cap on one foot's deviation from the base height
SLEW = 3.0          # mm per iteration, so one bad reading cannot snap a leg
H_LO, H_HI = 148.0, 192.0


def median(xs):
    return sorted(xs)[len(xs) // 2]


def sample(n=5, gap=0.01):
    rs, ps = [], []
    for _ in range(n):
        rp = dog.read_roll_pitch()
        if rp is not None:
            rs.append(rp[0])
            ps.append(rp[1])
        time.sleep(gap)
    return (median(rs), median(ps)) if rs else None


def pose_for(heights):
    """heights: {leg: mm}. Feet stay under the hips; only height changes."""
    pose = list(gait.NEUTRAL)
    for L, h in heights.items():
        hip, upp, low = gait.LEG_CH[L]
        a, k = gait.ik(0.0, h)
        pose[hip] = gait._clamp(gait.NEUTRAL[hip], hip)
        pose[upp] = gait._clamp(gait.to_logical(upp, a), upp)
        pose[low] = gait._clamp(gait.to_logical(low, k), low)
    return pose


def tilt_heights(base, d_roll_mm, d_pitch_mm):
    """Extend the left legs by d_roll_mm and the front legs by d_pitch_mm.

    h is how far the foot sits BELOW the hip, so a bigger h EXTENDS that leg
    and pushes its corner of the body UP. A positive d_roll_mm therefore tilts
    the body left-side UP, and a positive d_pitch_mm front-UP. Measured:
    +14 mm gives +14.65 deg of roll (see test_balance_math.py).
    """
    return {L: max(H_LO, min(H_HI, base
                             + (d_roll_mm if y > 0 else -d_roll_mm)
                             + (d_pitch_mm if x > 0 else -d_pitch_mm)))
            for L, (x, y) in LEG_XY.items()}


def correction(roll, pitch, gain):
    """Per-leg CHANGE in foot height that cancels a body tilt, mm.

    An increment, not a target. The attitude is a direct function of the four
    heights, so holding the body level against a standing lean needs the
    heights to HOLD an offset. Returning `base + dz` could not: the moment the
    tilt was nulled the target fell back to `base`, the offset was undone and
    the lean came straight back. Measured against a 3.4/-2.1 deg lean, that
    version oscillated between 1.8 and 3.7 deg forever, while accumulating the
    increment settles at 1.1 deg, inside the deadband
    (test_balance_math.py).

    `y * sr + x * sp` is how high the body already sits at this leg, so the
    leg has to come in by that much - hence the minus.
    """
    sr, sp = math.sin(math.radians(roll)), math.sin(math.radians(pitch))
    return {L: max(-MAX_CORR, min(MAX_CORR, -gain * (y * sr + x * sp)))
            for L, (x, y) in LEG_XY.items()}


# ------------------------------------------------------------------ storage
def load_cal():
    if not os.path.exists(ZERO_FILE):
        return None
    with open(ZERO_FILE) as f:
        return json.load(f)


def save_cal(**kw):
    z = load_cal() or {}
    z.update(kw)
    z["at"] = time.strftime("%Y-%m-%d %H:%M")
    with open(ZERO_FILE, "w") as f:
        json.dump(z, f, indent=2)
    return z


def to_body(d_roll, d_pitch, inv):
    """Sensor deltas -> the dog's own roll/pitch, via the measured inverse."""
    a, b, c, d = inv
    return a * d_roll + b * d_pitch, c * d_roll + d * d_pitch


# ------------------------------------------------------------------ modes
def _stand(settle):
    dog.setup(center=False)
    gait.reload_cfg()
    if not dog.imu_ready:
        raise SystemExit("IMU not ready")
    gait.ease_in(dog)
    time.sleep(settle)


def do_zero(settle):
    print("standing first - the offset must be captured in the pose it will hold")
    _stand(settle)
    rp = sample(n=21, gap=0.03)
    dog.relax()
    if rp is None:
        raise SystemExit("IMU returned nothing")
    save_cal(roll=rp[0], pitch=rp[1])
    print(f"zero captured: roll {rp[0]:+.2f}  pitch {rp[1]:+.2f}  -> {ZERO_FILE}")
    print("relaxed - legs limp")


def do_calib_axes(settle, d=14.0):
    """Tilt the dog by a KNOWN amount with its own legs and watch the IMU.

    Run on a FLAT floor. Two tests, one per axis, give the 2x2 matrix that
    turns sensor readings into body angles - rotation, scaling and signs all
    at once, none of them guessed.
    """
    print(f"standing - then tilting myself by +/-{d:.0f} mm per foot")
    _stand(settle)
    base = float(gait.G["standHeight"])

    def hold(dr, dp, tag):
        dog.move_to_pose(pose_for(tilt_heights(base, dr, dp)),
                         duration_s=0.8, steps=24)
        time.sleep(1.2)
        rp = sample(n=15, gap=0.02)
        print(f"  {tag:16s} sensor roll {rp[0]:+7.2f}  pitch {rp[1]:+7.2f}")
        return rp

    try:
        flat = hold(0.0, 0.0, "level")
        # Extending the LEFT legs lifts the left side of the body, so the
        # commanded body roll is POSITIVE in the +left-up convention. This
        # carried a minus for a while; it cancelled correction()'s own sign
        # error, so the loop moved the right way for the wrong reason.
        roll_cmd = math.degrees(math.atan2(2 * d, LATERAL))
        r_up = hold(d, 0.0, "left legs out")
        hold(0.0, 0.0, "back to level")
        pitch_cmd = math.degrees(math.atan2(2 * d, FOREAFT))
        p_up = hold(0.0, d, "front legs out")
        hold(0.0, 0.0, "back to level")
    finally:
        dog.relax()
        print("relaxed - legs limp")

    # Columns of M: sensor response per degree of commanded body angle.
    m11 = (r_up[0] - flat[0]) / roll_cmd
    m21 = (r_up[1] - flat[1]) / roll_cmd
    m12 = (p_up[0] - flat[0]) / pitch_cmd
    m22 = (p_up[1] - flat[1]) / pitch_cmd
    det = m11 * m22 - m12 * m21
    print(f"\n  commanded: roll {roll_cmd:+.2f} deg, pitch {pitch_cmd:+.2f} deg")
    print(f"  M = [[{m11:+.3f} {m12:+.3f}] [{m21:+.3f} {m22:+.3f}]]   det {det:+.4f}")
    if abs(det) < 0.02:
        raise SystemExit("the two axes gave nearly the same response - "
                         "the IMU cannot tell roll from pitch here. Check its mounting.")
    inv = [m22 / det, -m12 / det, -m21 / det, m11 / det]
    save_cal(inv=inv)
    chk_r, chk_p = to_body(r_up[0] - flat[0], r_up[1] - flat[1], inv)
    print(f"  check: the roll test reads back as roll {chk_r:+.2f}, pitch {chk_p:+.2f}"
          f"  (want {roll_cmd:+.2f} / 0.00)")
    print(f"saved -> {ZERO_FILE}")


def do_run(seconds, gain):
    cal = load_cal() or {}
    if "roll" not in cal:
        raise SystemExit("no zero offset - run `balance.py --zero` on a flat surface")
    if "inv" not in cal:
        raise SystemExit("axes not calibrated - run `balance.py --calib-axes` on a flat surface")
    z_roll, z_pitch, inv = cal["roll"], cal["pitch"], cal["inv"]
    print(f"zero roll {z_roll:+.2f} pitch {z_pitch:+.2f}   inv {[round(v,3) for v in inv]}")

    _stand(0.8)
    base = float(gait.G["standHeight"])
    print(f"balancing {seconds:.0f}s  base {base:.0f}mm  gain {gain:.2f}  "
          f"deadband {DEADBAND} deg")
    print("   t    roll   pitch  |  FL    FR    BL    BR   (mm)")

    t0, last = time.time(), {L: base for L in LEG_XY}
    worst = 0.0
    try:
        while time.time() - t0 < seconds:
            rp = sample()
            if rp is None:
                time.sleep(0.05)
                continue
            roll, pitch = to_body(rp[0] - z_roll, rp[1] - z_pitch, inv)
            r = 0.0 if abs(roll) < DEADBAND else roll
            p = 0.0 if abs(pitch) < DEADBAND else pitch
            step = correction(r, p, gain)
            heights = {L: max(H_LO, min(H_HI,
                              last[L] + max(-SLEW, min(SLEW, step[L]))))
                       for L in step}
            dog.move_to_pose(pose_for(heights), duration_s=0.12, steps=4)
            last = heights
            worst = max(worst, abs(roll) + abs(pitch))
            print(f"  {time.time()-t0:4.1f}  {roll:+6.2f}  {pitch:+6.2f}  |  "
                  + "  ".join(f"{heights[L]:4.0f}" for L in (0, 1, 2, 3)))
    except KeyboardInterrupt:
        print("interrupted")
    finally:
        dog.relax()
        print("relaxed - legs limp")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--zero", action="store_true",
                    help="capture the flat-surface offset, then exit")
    ap.add_argument("--calib-axes", action="store_true", dest="calib_axes",
                    help="on a FLAT floor: tilt itself and measure the IMU mapping")
    ap.add_argument("--run", type=float, metavar="SEC", nargs="?", const=20.0,
                    help="balance for SEC seconds (default 20), then go limp")
    ap.add_argument("--gain", type=float, default=1.0)
    ap.add_argument("--settle", type=float, default=1.5)
    a = ap.parse_args()

    if a.zero:
        do_zero(a.settle)
    elif a.calib_axes:
        do_calib_axes(a.settle)
    elif a.run is not None:
        do_run(a.run, a.gain)
    else:
        ap.error("pass --zero, --calib-axes or --run")


if __name__ == "__main__":
    main()
