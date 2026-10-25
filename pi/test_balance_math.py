"""Does balance.py's control maths actually cancel a tilt? Fake IMU, no hardware.

Written because two sign errors in balance.py used to cancel each other, so the
loop moved the right way for the wrong reason and nothing on the robot would
have revealed it. It pins down three things that a hardware session would
otherwise have to discover the expensive way:

  * which way tilt_heights actually tilts the dog (h is depth BELOW the hip, so
    a bigger h EXTENDS the leg and lifts that corner),
  * that do_calib_axes recovers true body angles through a badly misaligned
    sensor, and
  * that accumulating correction()'s increment settles, where chasing an
    absolute target around `base` oscillates forever.
"""
import math
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

# balance.py imports main for the hardware; nothing here touches it.
sys.modules.setdefault("main", types.ModuleType("main"))

import balance as B                                    # noqa: E402

LAT, FORE = B.LATERAL, B.FOREAFT
BASE = 170.0
BIAS = (3.4, -2.1)          # the standing lean the controller has to hold out


def attitude(heights):
    """Foot heights (mm below hip, feet flat on the floor) -> body roll/pitch.

    Inverse of tilt_heights: a leg reaching further down holds its corner of
    the body higher. +roll = left side up, +pitch = front up.
    """
    sel = lambda f: [heights[L] for L, (x, y) in B.LEG_XY.items() if f(x, y)]
    roll = math.atan2(sum(sel(lambda x, y: y > 0)) / 2
                      - sum(sel(lambda x, y: y < 0)) / 2, LAT)
    pitch = math.atan2(sum(sel(lambda x, y: x > 0)) / 2
                       - sum(sel(lambda x, y: x < 0)) / 2, FORE)
    return math.degrees(roll), math.degrees(pitch)


def make_sensor(rot_deg=131.0, sx=1.08, sy=0.92):
    """An IMU mounted at a silly angle: true body angles -> what it reports."""
    th = math.radians(rot_deg)
    A = (sx * math.cos(th), -sy * math.sin(th), sx * math.sin(th), sy * math.cos(th))
    return lambda r, p: (A[0] * r + A[1] * p, A[2] * r + A[3] * p)


def calibrate(sensor, d=14.0):
    """Replay do_calib_axes against the fake sensor; return (flat, inv)."""
    flat = sensor(*attitude(B.tilt_heights(BASE, 0.0, 0.0)))
    r_up = sensor(*attitude(B.tilt_heights(BASE, d, 0.0)))
    p_up = sensor(*attitude(B.tilt_heights(BASE, 0.0, d)))
    roll_cmd = math.degrees(math.atan2(2 * d, LAT))
    pitch_cmd = math.degrees(math.atan2(2 * d, FORE))
    m11 = (r_up[0] - flat[0]) / roll_cmd
    m21 = (r_up[1] - flat[1]) / roll_cmd
    m12 = (p_up[0] - flat[0]) / pitch_cmd
    m22 = (p_up[1] - flat[1]) / pitch_cmd
    det = m11 * m22 - m12 * m21
    inv = [m22 / det, -m12 / det, -m21 / det, m11 / det]
    return flat, inv, det, (roll_cmd, pitch_cmd), r_up


def run_loop(sensor, flat, inv, gain=1.0, iters=40, absolute=False):
    """Closed loop. absolute=True reproduces the old `base + dz` behaviour."""
    h = {L: BASE for L in B.LEG_XY}
    hist = []
    for _ in range(iters):
        tr, tp = attitude(h)
        tr, tp = tr + BIAS[0], tp + BIAS[1]
        hist.append(abs(tr) + abs(tp))
        s = sensor(tr, tp)
        mr, mp = B.to_body(s[0] - flat[0], s[1] - flat[1], inv)
        mr = 0.0 if abs(mr) < B.DEADBAND else mr
        mp = 0.0 if abs(mp) < B.DEADBAND else mp
        step = B.correction(mr, mp, gain)
        if absolute:
            step = {L: (BASE + step[L]) - h[L] for L in step}
        h = {L: max(B.H_LO, min(B.H_HI,
                    h[L] + max(-B.SLEW, min(B.SLEW, step[L])))) for L in step}
    return hist


def main():
    fails = 0

    # ---- 1. geometry: which way does a positive d_roll_mm tilt the dog?
    r, _ = attitude(B.tilt_heights(BASE, 14.0, 0.0))
    _, p = attitude(B.tilt_heights(BASE, 0.0, 14.0))
    print(f"tilt_heights(+14 mm): body roll {r:+.2f} deg, pitch {p:+.2f} deg")
    if r <= 0 or p <= 0:
        print("FAIL extending the left/front legs must raise that side")
        fails += 1

    # ---- 2. the calibration must recover the true angle through a bad mounting
    sensor = make_sensor()
    flat, inv, det, (roll_cmd, _), r_up = calibrate(sensor)
    print(f"\ncommanded roll {roll_cmd:+.2f} deg, dog really rolls {r:+.2f} deg"
          f"  -> {'agree' if roll_cmd * r > 0 else 'DISAGREE'}")
    if abs(det) < 0.02:
        print("FAIL calibration is singular")
        fails += 1
    got = B.to_body(r_up[0] - flat[0], r_up[1] - flat[1], inv)
    print(f"to_body recovers roll {got[0]:+.2f}, pitch {got[1]:+.2f}"
          f"   (want {r:+.2f} / 0.00)")
    if abs(got[0] - r) > 0.05 or abs(got[1]) > 0.05:
        print("FAIL to_body does not recover the true body angle")
        fails += 1

    # ---- 3. does the loop settle, and does it beat the old behaviour?
    inc = run_loop(sensor, flat, inv)
    absl = run_loop(sensor, flat, inv, absolute=True)
    tail_i = inc[-8:]
    tail_a = absl[-8:]
    print(f"\nstanding lean {abs(BIAS[0])+abs(BIAS[1]):.3f} deg")
    print(f"  incremental  settles at {inc[-1]:6.3f} deg"
          f"   (last 8 spread {max(tail_i)-min(tail_i):.3f})")
    print(f"  absolute     ends at    {absl[-1]:6.3f} deg"
          f"   (last 8 spread {max(tail_a)-min(tail_a):.3f})  <- the old way")

    if inc[-1] > B.DEADBAND:
        print(f"FAIL did not settle inside the deadband ({B.DEADBAND} deg)")
        fails += 1
    if max(tail_i) - min(tail_i) > 0.01:
        print("FAIL incremental loop is still oscillating")
        fails += 1
    if inc[-1] >= absl[-1] and max(tail_a) - min(tail_a) < 0.01:
        print("FAIL incremental is no better than the absolute version")
        fails += 1

    print(f"\nFAILURES: {fails}")
    return fails


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
