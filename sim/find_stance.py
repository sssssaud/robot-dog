"""Before asking 'does it walk', ask 'does it stand'.

check_gait showed the dog falling. Either the gait is bad or STAND (what
servo-90 means in URDF radians) is wrong. STAND was a guess, so test it:
sweep hip2/knee, drop the dog on the stance pose, see which posture is still
upright and level after 2 seconds of gravity.
"""
import sys, math, itertools
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent / "pi"))
import pybullet as p
import gait, robot
from robot import SimDog

best = []
for hip2, knee in itertools.product([0.3,0.5,0.7,0.9,1.1], [-1.7,-1.5,-1.3,-1.1,-0.9]):
    robot.STAND = {"hip1": 0.0, "hip2": hip2, "knee": knee}
    d = SimDog(gui=False, height=0.30)
    d.apply(gait.stance())
    d.settle(2.0)
    x, y, z = d.xy()
    roll, pitch, yaw = d.rpy()
    tilt = math.hypot(roll, pitch)
    best.append((tilt, z*100, hip2, knee, roll, pitch))
    p.disconnect()

best.sort()
print(f"{'hip2':>5} {'knee':>6} | {'height':>7} {'roll':>7} {'pitch':>7} {'tilt':>6}")
for tilt, z, hip2, knee, roll, pitch in best[:8]:
    flag = "  <-- stable" if tilt < 5 and z > 8 else ""
    print(f"{hip2:5.1f} {knee:6.1f} | {z:6.1f}cm {roll:+7.1f} {pitch:+7.1f} {tilt:6.1f}{flag}")
