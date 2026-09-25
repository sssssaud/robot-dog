"""Which joints of the right-hand legs need their sign flipped?

The real robot inverts all 6 channels of FR+BR because those servos are
mounted mirrored. The URDF is NOT mirrored in orientation - both sides share
axis 1 0 0 (roll) and 0 1 0 (pitch/knee) - so copying the robot's invert
blindly makes the right legs swing backwards. Test the four candidates.
"""
import sys, math
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent / "pi"))
import pybullet as p
import gait, robot
from robot import SimDog

RIGHT = (3,4,5,9,10,11)
def mask(roll, pitch_knee):
    return [ (ch in RIGHT) and ((roll if ch%3==0 else pitch_knee))
             for ch in range(12) ]

VARIANTS = {
    "A all (current)": mask(True,  True),
    "B roll only":     mask(True,  False),
    "C none":          mask(False, False),
    "D pitch+knee":    mask(False, True),
}
DIRS = {"walk": (+1, False), "back": (-1, False),
        "turnl": (+1, True), "turnr": (-1, True)}

for label, inv in VARIANTS.items():
    robot.INVERT = inv
    out = []
    for cmd, (d, turn) in DIRS.items():
        dog = SimDog(gui=False, height=0.30)
        dog.apply(gait.stance()); dog.settle(1.0)
        x0, y0, _ = dog.xy()
        for _ in range(3):
            for _t, pose in gait.crawl_frames(d, turn):
                dog.move_to_pose(pose, duration_s=gait.G["tPhase"])
        x1, y1, z1 = dog.xy()
        r, pi_, yaw = dog.rpy()
        tilt = math.hypot(r, pi_)
        dist = math.hypot(x1-x0, y1-y0) * 100
        ok = "ok " if tilt < 25 and z1 > 0.08 else "FELL"
        out.append(f"{cmd}:{ok} d={dist:4.1f}cm tilt={tilt:5.1f} yaw={yaw:+6.1f}")
        p.disconnect()
    print(f"{label:16s} | " + " | ".join(out))
