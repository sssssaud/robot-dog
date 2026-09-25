"""Does the real crawl gait actually work on the real robot's geometry?

Two questions, both answered without touching hardware:
  1. does every commanded pose stay inside the URDF joint limits?
     (outside = the real leg hits its mechanical stop and the servo stalls -
      that is how the nylon gears stripped)
  2. does the dog actually move forward, or just shuffle and fall over?
"""
import sys, math
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent / "pi"))

import gait
from robot import SimDog, to_joint, CH2JOINT, LEGS

DIRS = {"walk": (+1, False), "back": (-1, False),
        "turnl": (+1, True), "turnr": (-1, True)}


def check_limits(dog):
    """Every pose the gait can command, against the URDF's real limits."""
    bad = []
    poses = [gait.stance()]
    for d, turn in DIRS.values():
        poses += [pose for _, pose in gait.crawl_frames(d, turn)]
    for pose in poses:
        for ch, deg in enumerate(pose):
            name = CH2JOINT[ch]
            idx, lo, hi, _ = dog.joint[name]
            a = to_joint(ch, deg)
            if not (lo <= a <= hi):
                over = (a - hi) if a > hi else (lo - a)
                bad.append((name, deg, math.degrees(a), math.degrees(over)))
    return len(poses), bad


def walk_test(dog, cmd, cycles=3):
    d, turn = DIRS[cmd]
    dog.apply(gait.stance()); dog.settle(1.0)
    x0, y0, _ = dog.xy()
    for _ in range(cycles):
        for _tag, pose in gait.crawl_frames(d, turn):
            dog.move_to_pose(pose, duration_s=gait.G["tPhase"])
    dog.apply(gait.stance()); dog.settle(0.5)
    x1, y1, z1 = dog.xy()
    roll, pitch, yaw = dog.rpy()
    return dict(dx=(x1-x0)*100, dy=(y1-y0)*100, z=z1*100,
                roll=roll, pitch=pitch, yaw=yaw)


if __name__ == "__main__":
    dog = SimDog(gui="--gui" in sys.argv, height=0.30)

    n, bad = check_limits(dog)
    print(f"[1] joint limits: {n} poses x 12 channels")
    if bad:
        print(f"    !! {len(bad)} commands land outside the limit:")
        for name, deg, got, over in bad[:8]:
            print(f"       {name:9s} servo {deg:6.1f} -> {got:+7.1f} deg  ({over:.1f} over)")
    else:
        print("    OK - nothing hits a mechanical stop")

    print(f"\n[2] does it move? (3 cycles each, cm and degrees)")
    for cmd in DIRS:
        r = walk_test(dog, cmd)
        print(f"    {cmd:6s} dx={r['dx']:+6.1f} dy={r['dy']:+6.1f} "
              f"height={r['z']:5.1f}  roll={r['roll']:+6.1f} pitch={r['pitch']:+6.1f} yaw={r['yaw']:+7.1f}")
        dog.__init__(gui=False, height=0.30)   # fresh dog per direction
