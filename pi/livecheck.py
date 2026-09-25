#!/usr/bin/env python3
"""
livecheck.py - verify servo directions against the IMU before walking.

Commands small, slow body tilts and reports what the BNO055 actually measured.
If a measured tilt has the wrong sign, the invert[] flag for those channels is
wrong. Never lifts a foot; always parks in stance.

    ./.venv/bin/python livecheck.py
"""
import time
import gait
import main as dog

AMP = 12.0          # degrees of commanded tilt - deliberately small
SETTLE = 1.2        # seconds to let the body stop swinging before reading


def read(n=12):
    """Median-ish average roll/pitch over a few samples."""
    rs, ps = [], []
    for _ in range(n):
        rp = dog.read_roll_pitch()
        if rp:
            rs.append(rp[0]); ps.append(rp[1])
        time.sleep(0.03)
    if not rs:
        return None
    return sum(rs) / len(rs), sum(ps) / len(ps)


def pose_hips(v):
    p = gait.stance()
    for L in range(4):
        p[gait.LEG_CH[L][0]] = 90.0 + v
    return p


def pose_upps(v):
    p = gait.stance()
    for L in range(4):
        p[gait.LEG_CH[L][1]] = 90.0 + v
    return p


def go(label, pose, base):
    dog.move_to_pose(pose, duration_s=1.5, steps=45)
    time.sleep(SETTLE)
    rp = read()
    if rp is None:
        print(f"  {label:14s} IMU gave nothing")
        return None
    dr, dp = rp[0] - base[0], rp[1] - base[1]
    print(f"  {label:14s} d_roll={dr:+7.2f}  d_pitch={dp:+7.2f}")
    return dr, dp


def main():
    dog.setup()
    if not dog.imu_ready:
        raise SystemExit("IMU not ready - cannot verify directions this way.")

    print("\nsettling into stance")
    dog.move_to_pose(gait.stance(), duration_s=2.0, steps=60)
    time.sleep(SETTLE)
    base = read(20)
    if base is None:
        raise SystemExit("IMU returned no data at rest.")
    print(f"baseline roll={base[0]:+.2f} pitch={base[1]:+.2f}\n")

    print("HIP test (all four hips together -> body should ROLL):")
    a = go(f"hips {-AMP:+.0f}", pose_hips(-AMP), base)
    dog.move_to_pose(gait.stance(), duration_s=1.2, steps=36)
    b = go(f"hips {+AMP:+.0f}", pose_hips(+AMP), base)
    dog.move_to_pose(gait.stance(), duration_s=1.2, steps=36)

    print("\nUPP test (all four uppers together -> body should PITCH):")
    c = go(f"upps {-AMP:+.0f}", pose_upps(-AMP), base)
    dog.move_to_pose(gait.stance(), duration_s=1.2, steps=36)
    d = go(f"upps {+AMP:+.0f}", pose_upps(+AMP), base)

    print("\nparking in stance")
    dog.move_to_pose(gait.stance(), duration_s=1.5, steps=45)

    print("\n--- verdict ---")
    if a and b:
        sep = abs(a[0] - b[0])
        print(f"roll separation between the two hip commands: {sep:.2f} deg")
        if sep < 2.0:
            print("  X hips barely tilt the body. Either the harness is taking the")
            print("    weight, or the hip channels are splaying instead of leaning.")
        elif (a[0] < 0) == (b[0] < 0):
            print("  X both hip commands tilted the SAME way -> hip invert[] is wrong.")
        else:
            print("  OK hips lean the body both ways. HIP invert[] signs are consistent.")
    if c and d:
        sep = abs(c[1] - d[1])
        print(f"pitch separation between the two upper commands: {sep:.2f} deg")
        if sep < 2.0:
            print("  X uppers barely pitch the body (harness bearing the load?).")
        elif (c[1] < 0) == (d[1] < 0):
            print("  X both upper commands pitched the SAME way -> UPP invert[] wrong.")
        else:
            print("  OK uppers pitch the body both ways. UPP invert[] signs consistent.")


if __name__ == "__main__":
    main()
