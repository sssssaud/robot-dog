"""Walk the foot-space gait with the IMU balance loop closed around it.

The support margin is exactly 0.00 mm whenever a foot lifts (geometry: every
diagonal of a rectangular footprint passes through its centre), so this gait
cannot be statically stable - it needs feedback. balance.py corrects by per-leg
foot HEIGHT, which needs no hip travel, so the two compose cleanly: the gait
sets each foot's (u, h) and balance adds a dh per leg.

--open skips the correction, to measure what the hand was doing.
"""
import math, sys, time
sys.path.insert(0, "/home/senpai/robodog")
import main as dog
import gait
import balance as B

OPEN = "--open" in sys.argv
CYCLES = 6
CAP = 15.0          # mm, tighter than balance.MAX_CORR so a swinging foot still clears

cal = B.load_cal()
z_roll, z_pitch, inv = cal["roll"], cal["pitch"], cal["inv"]
dog.setup(center=False)
gait.reload_cfg()
if not dog.imu_ready:
    raise SystemExit("IMU not ready")

S = int(gait.G["samples"])
DT = 1.0 / (float(gait.G["cycleHz"]) * S)


def walk_pose(phase, dh):
    """gait's foot targets, with balance's per-leg height offset folded in."""
    pose = list(gait.NEUTRAL)
    for L, (u, h, _air) in enumerate(gait.foot_targets(phase)):
        hip, upp, low = gait.LEG_CH[L]
        a, k = gait.ik(u, h + dh[L])
        pose[hip] = gait._clamp(gait.NEUTRAL[hip], hip)
        pose[upp] = gait._clamp(gait.to_logical(upp, a), upp)
        pose[low] = gait._clamp(gait.to_logical(low, k), low)
    return pose


gait.ease_in(dog)
time.sleep(1.0)
dh = {L: 0.0 for L in range(4)}
rolls, pitches = [], []
print(f"{'open loop' if OPEN else 'balance CLOSED'}  {CYCLES} cycles at "
      f"{gait.G['cycleHz']:g} Hz, stride {gait.G['strideMm']:g} mm, cap {CAP:g} mm")
print(" cyc    roll   pitch  |tilt| |   dFL  dFR  dBL  dBR")
try:
    for c in range(CYCLES):
        for i in range(S):
            ph = i / S
            rp = B.sample(n=1)
            if rp is not None:
                r, p = B.to_body(rp[0] - z_roll, rp[1] - z_pitch, inv)
                rolls.append(r); pitches.append(p)
                if not OPEN:
                    rr = 0.0 if abs(r) < B.DEADBAND else r
                    pp = 0.0 if abs(p) < B.DEADBAND else p
                    step = B.correction(rr, pp, 1.0)
                    dh = {L: max(-CAP, min(CAP, dh[L] + max(-B.SLEW, min(B.SLEW, step[L]))))
                          for L in step}
            dog.move_to_pose(walk_pose(ph, dh), duration_s=DT, steps=3)
        r = rolls[-1] if rolls else 0.0
        p = pitches[-1] if pitches else 0.0
        print(f" {c+1}/{CYCLES}  {r:+7.2f} {p:+7.2f}  {abs(r)+abs(p):6.2f} | "
              + "  ".join(f"{dh[L]:+4.0f}" for L in range(4)))
finally:
    dog.relax()

if rolls:
    print(f"\nover {len(rolls)} samples:")
    print(f"  roll  mean {sum(rolls)/len(rolls):+6.2f}  range {min(rolls):+6.2f}..{max(rolls):+6.2f}")
    print(f"  pitch mean {sum(pitches)/len(pitches):+6.2f}  range {min(pitches):+6.2f}..{max(pitches):+6.2f}")
    worst = max(abs(r) + abs(p) for r, p in zip(rolls, pitches))
    print(f"  worst |tilt| {worst:.2f} deg   -> {'FELL' if worst > 45 else 'stayed up'}")
