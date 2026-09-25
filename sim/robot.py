"""Map gait.py's 12 servo angles onto the pavlov_mini URDF joints.

gait.py speaks servo degrees where 90 is neutral. The URDF speaks radians with
a built-in crouch: the knee's legal range is -135..-30 deg, so a naive
(deg - 90) mapping lands outside the limit and the leg locks. STAND below is
the posture 90/90/90 means, and it is the calibration knob - if the sim dog
stands differently from the real one, tune STAND, never the gait.
"""
import math
from pathlib import Path
import pybullet as p

URDF = Path(__file__).parent / "urdf" / "pavlov_mg995.urdf"

# gait.py channel order: FL(0,1,2) FR(3,4,5) BL(6,7,8) BR(9,10,11)
# each leg is (HIP=roll, UPP=pitch, LOW=knee)
LEGS = ("fl", "fr", "bl", "br")
CH2JOINT = [f"{j}_{leg}" for leg in LEGS for j in ("hip1", "hip2", "knee")]

# what servo-90 means, in URDF radians, per joint role
STAND = {"hip1": 0.00, "hip2": 0.30, "knee": -1.70}   # from find_stance.py: tilt 0.2 deg

# real robot inverts FR and BR (calibration.json); the URDF is not mirrored,
# so the same flip has to happen here or the right legs walk backwards.
INVERT = [False]*3 + [True]*3 + [False]*3 + [True]*3


def _role(ch):
    return ("hip1", "hip2", "knee")[ch % 3]


def to_joint(ch, deg):
    """One servo angle (degrees, 90 = neutral) -> URDF joint angle (radians)."""
    d = (180.0 - deg) if INVERT[ch] else deg
    return STAND[_role(ch)] + math.radians(d - 90.0)


class SimDog:
    """Same surface as the real dog module: move_to_pose(pose, duration_s, steps)."""

    def __init__(self, gui=False, height=0.22):
        p.connect(p.GUI if gui else p.DIRECT)
        p.setGravity(0, 0, -9.81)
        p.setAdditionalSearchPath(__import__("pybullet_data").getDataPath())
        self.plane = p.loadURDF("plane.urdf")
        self.body = p.loadURDF(str(URDF), [0, 0, height], useFixedBase=False)
        self.joint = {}
        for i in range(p.getNumJoints(self.body)):
            ji = p.getJointInfo(self.body, i)
            if ji[2] == p.JOINT_REVOLUTE:
                self.joint[ji[1].decode()] = (i, ji[8], ji[9], ji[10])

    def apply(self, pose):
        for ch, deg in enumerate(pose):
            idx, lo, hi, eff = self.joint[CH2JOINT[ch]]
            a = max(lo, min(hi, to_joint(ch, deg)))
            p.setJointMotorControl2(self.body, idx, p.POSITION_CONTROL,
                                    targetPosition=a, force=eff)

    def move_to_pose(self, pose, duration_s=0.22, steps=12):
        self.apply(pose)
        for _ in range(max(1, int(duration_s * 240))):
            p.stepSimulation()

    def settle(self, seconds=1.0):
        for _ in range(int(seconds * 240)):
            p.stepSimulation()

    def xy(self):
        return p.getBasePositionAndOrientation(self.body)[0]

    def rpy(self):
        q = p.getBasePositionAndOrientation(self.body)[1]
        return [math.degrees(a) for a in p.getEulerFromQuaternion(q)]
