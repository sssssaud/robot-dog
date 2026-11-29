"""Tilt the dog deliberately, then let the balance loop pull it back.

--run only proves the dog stands level; the tilt never leaves the deadband so
the controller never acts. This forces a known tilt and logs the recovery, so
the incremental-correction fix gets tested on hardware rather than in a model.
"""
import math, time, sys
sys.path.insert(0, "/home/senpai/robodog")
import main as dog
import gait
import balance as B

cal = B.load_cal()
z_roll, z_pitch, inv = cal["roll"], cal["pitch"], cal["inv"]
dog.setup(center=False)
gait.reload_cfg()
if not dog.imu_ready:
    raise SystemExit("IMU not ready")
gait.ease_in(dog)
time.sleep(1.0)

base = float(gait.G["standHeight"])
TILT = 12.0          # mm per foot, well outside the deadband

def body():
    rp = B.sample()
    if rp is None:
        return None
    return B.to_body(rp[0] - z_roll, rp[1] - z_pitch, inv)

try:
    print(f"base {base:.0f} mm, deadband {B.DEADBAND} deg, slew {B.SLEW} mm\n")
    for tag, dr, dp in (("roll  +12mm", TILT, 0.0), ("pitch +12mm", 0.0, TILT)):
        heights = B.tilt_heights(base, dr, dp)
        dog.move_to_pose(B.pose_for(heights), duration_s=0.8, steps=24)
        time.sleep(1.2)
        r0 = body()
        print(f"{tag}: forced tilt -> roll {r0[0]:+6.2f}  pitch {r0[1]:+6.2f}"
              f"   |tilt| {abs(r0[0])+abs(r0[1]):5.2f}")
        print("   t    roll   pitch |  FL  FR  BL  BR")
        last = dict(heights)
        t0 = time.time()
        while time.time() - t0 < 8.0:
            rp = body()
            if rp is None:
                time.sleep(0.05); continue
            r = 0.0 if abs(rp[0]) < B.DEADBAND else rp[0]
            p = 0.0 if abs(rp[1]) < B.DEADBAND else rp[1]
            step = B.correction(r, p, 1.0)
            last = {L: max(B.H_LO, min(B.H_HI,
                        last[L] + max(-B.SLEW, min(B.SLEW, step[L])))) for L in step}
            dog.move_to_pose(B.pose_for(last), duration_s=0.12, steps=4)
            el = time.time() - t0
            if int(el * 2) % 4 == 0:
                print(f"  {el:4.1f}  {rp[0]:+6.2f}  {rp[1]:+6.2f} | "
                      + " ".join(f"{last[L]:3.0f}" for L in (0, 1, 2, 3)))
        fin = body()
        print(f"   settled at roll {fin[0]:+6.2f}  pitch {fin[1]:+6.2f}"
              f"   |tilt| {abs(fin[0])+abs(fin[1]):5.2f}"
              f"   (started {abs(r0[0])+abs(r0[1]):5.2f})\n")
finally:
    dog.relax()
    print("relaxed - legs limp")
