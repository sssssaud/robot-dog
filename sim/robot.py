"""Drive the pavlov_mg995 URDF with the real dog's own kinematics.

The point of this module is that the sim and the real dog agree on what an
angle MEANS. It does not re-derive the mapping: it imports `pi/gait.py` - the
code the real dog actually runs - and inverts gait's own `to_logical`, so the
sim cannot drift away from the robot.

The previous version assumed "servo 90 is neutral" and carried its own STAND
fitted by find_stance.py. Both were wrong. The real centres are
133/40/150/88/125/108/28/134/83/87/134/114, nowhere near 90, and gait's
centre knee is -30 deg (its mechanical stop) against find_stance's -97.4 deg.
A policy trained on the old mapping would command angles that mean something
else on the hardware.

Joint limits come from calibration.json intersected with the URDF, because the
real dog is mechanically asymmetric: FL_HIP can only travel -15..0 deg and
BL_HIP -28..+1, while FR/BR get a full +-15. A sim with free hips learns
weight shifts the real dog physically cannot perform.
"""
import json
import math
import sys
from pathlib import Path

import pybullet as p

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pi"))
import gait                                            # noqa: E402  (needs the path above)

gait.reload_cfg()

URDF = Path(__file__).parent / "urdf" / "pavlov_mg995.urdf"

# gait channel order: FL(0,1,2) FR(3,4,5) BL(6,7,8) BR(9,10,11)
# gait's ROLE ("hip","upp","low") maps onto the URDF's ("hip1","hip2","knee").
LEGS = ("fl", "fr", "bl", "br")
CH2JOINT = [f"{j}_{leg}" for leg in LEGS for j in ("hip1", "hip2", "knee")]


def physical(ch, logical):
    """Servo logical angle -> physical joint degrees. Inverse of gait.to_logical.

    gait.to_logical is  NEUTRAL[ch] + sign*(physical - STAND[role]) , and sign
    is +-1, so the inverse is the same expression read the other way. gait's
    physical degrees ARE URDF degrees - gait was written against this URDF,
    which is why its centre knee (-30) is exactly the URDF's straightest limit.
    """
    return gait.STAND[gait.ROLE[ch % 3]] + gait.sign_of(ch) * (logical - gait.NEUTRAL[ch])


def urdf_thigh(a_deg, k_deg):
    """Reflect a thigh angle about the vertical through the hip.

    This URDF's fore-aft runs opposite to the real dog's mounting: a thigh
    angle that throws the foot FORWARD on the robot throws it BACKWARD here.
    Measured directly, body bolted to the world - commanding ik(+u) put the
    foot at -u for every u, with the height exact:

        want_u   ik(+u) measured   ik(-u) measured
         +80.0      u -80.0           u +80.0
         +40.0      u -40.0           u +40.0
           0.0      u   0.0           u   0.0     <- why stance alone looked fine
         -40.0      u +40.0           u -40.0

    So the sim must be driven with ik(-u, h). ik(-u, h) returns the SAME knee
    (its cosine rule depends on u squared) and a thigh of -atan2(u,h) - B,
    which equals -2B - a. At stance that is a no-op, so the stance geometry
    this module already verifies is untouched.

    The fix belongs here, not in gait.py: gait drives the real dog forward
    correctly, so it is the URDF that disagrees with the robot.
    """
    k = math.radians(k_deg)
    B = math.atan2(gait.TIBIA * math.sin(k), gait.FEMUR + gait.TIBIA * math.cos(k))
    return -2.0 * math.degrees(B) - a_deg


def _servo_limits():
    """Per-channel (lo, hi) in physical degrees, from the real calibration."""
    cal = json.loads((ROOT / "pi" / "calibration.json").read_text())
    out = {}
    for s in cal["servos"]:
        ch = s["ch"]
        a, b = physical(ch, float(s["min"])), physical(ch, float(s["max"]))
        out[ch] = (min(a, b), max(a, b))
    return out


SERVO_LIMIT = _servo_limits()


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
                # (index, urdf_lower, urdf_upper, max_force, max_velocity)
                self.joint[ji[1].decode()] = (i, ji[8], ji[9], ji[10], ji[11])

    def limits(self, ch):
        """(lo, hi) radians the sim will actually allow: calibration AND urdf."""
        _idx, ulo, uhi, _f, _v = self.joint[CH2JOINT[ch]]
        slo, shi = SERVO_LIMIT[ch]
        return max(ulo, math.radians(slo)), min(uhi, math.radians(shi))

    def apply(self, pose):
        for ch, deg in enumerate(pose):
            idx, _ulo, _uhi, force, vel = self.joint[CH2JOINT[ch]]
            lo, hi = self.limits(ch)
            ph = physical(ch, deg)
            if ch % 3 == 1:                       # thigh: mirror fore-aft
                knee_ch = ch + 1
                ph = urdf_thigh(ph, physical(knee_ch, pose[knee_ch]))
            a = max(lo, min(hi, math.radians(ph)))
            # Servos are position devices with a torque ceiling, not torque
            # sources - force is the MG995 stall limit from the URDF (1.0 Nm).
            p.setJointMotorControl2(self.body, idx, p.POSITION_CONTROL,
                                    targetPosition=a, force=force, maxVelocity=vel)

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


def _check():
    """Does the sim agree with the real dog about what an angle means?"""
    fails = 0

    # 1. physical() must invert gait.to_logical exactly.
    for ch in range(12):
        for phys in (-120.0, -63.58, -30.0, 0.0, 15.0, 45.0):
            back = physical(ch, gait.to_logical(ch, phys))
            if abs(back - phys) > 1e-9:
                print(f"FAIL roundtrip ch{ch} {phys} -> {back}")
                fails += 1

    # 2. The real stance must be geometrically symmetric: four identical legs.
    #    This is the strong check - 12 unrelated servo numbers collapsing onto
    #    three angles can only happen if the mapping is right.
    pose = gait.ik_stance()
    want = [physical(0, pose[0]), physical(1, pose[1]), physical(2, pose[2])]
    for ch in range(12):
        got = physical(ch, pose[ch])
        if abs(got - want[ch % 3]) > 1e-6:
            print(f"FAIL stance asymmetry ch{ch}: {got:.3f} != {want[ch % 3]:.3f}")
            fails += 1
    print(f"stance physical angles: hip {want[0]:+.2f}  thigh {want[1]:+.2f}  knee {want[2]:+.2f}")

    # 3. Every calibrated centre must be reachable inside the URDF limits.
    #    Read the limits from the URDF - hardcoding them hid a real mismatch
    #    once (the thigh is 0..135, not -45..90, so a wrong table passed).
    d = SimDog()
    for ch in range(12):
        lo, hi = (math.degrees(v) for v in d.limits(ch))
        ctr = physical(ch, gait.NEUTRAL[ch])
        # 1e-3 deg, not 1e-6: the URDF stores rounded radians (-0.52360 is
        # -30.0000164 deg), and a servo cannot resolve better than ~0.3 deg.
        if not lo - 1e-3 <= ctr <= hi + 1e-3:
            print(f"FAIL centre ch{ch} physical {ctr:.2f} outside allowed {lo:.2f}..{hi:.2f}")
            fails += 1

    # 3b. Can the configured gait actually be executed, or is it clamped?
    #     The real dog clamps too (measured foot sweep is 149 mm, not the
    #     configured 200 mm stride), so agreement here matters more than range.
    S, H = float(gait.G["strideMm"]), float(gait.G["standHeight"])
    clamped = []
    for n in range(13):
        u = S / 2 - S * n / 12
        a, k = gait.ik(u, H)
        for role_ch, val in ((1, a), (2, k)):
            lo, hi = (math.degrees(v) for v in d.limits(role_ch))
            if not lo <= val <= hi:
                clamped.append((round(u, 1), role_ch, round(val, 2)))
    print(f"gait samples clamped by a joint limit: {len(clamped)} of 26")
    if clamped:
        print(f"  e.g. {clamped[:3]}  (stride {S} mm at h {H} mm asks for more "
              f"reach than the leg has - the real dog clamps here too)")

    # 3c. Does a planted foot actually LAND on its target? Every other check
    #     here passed while the fore-aft was mirrored, because at stance u = 0
    #     and -0 == 0. Only a non-zero u exposes it.
    import pybullet as _p
    _p.connect(_p.DIRECT)
    fixed = _p.loadURDF(str(URDF), [0, 0, 0.5], useFixedBase=True)
    jn, ln = {}, {}
    for i in range(_p.getNumJoints(fixed)):
        ji = _p.getJointInfo(fixed, i)
        if ji[2] == _p.JOINT_REVOLUTE:
            jn[ji[1].decode()] = i
        ln[ji[12].decode()] = i
    worst_u = worst_h = 0.0
    for n in range(int(gait.G["samples"])):
        ph = n / float(gait.G["samples"])
        pose = gait.ik_pose(ph)
        for ch, deg in enumerate(pose):
            v = physical(ch, deg)
            if ch % 3 == 1:
                v = urdf_thigh(v, physical(ch + 1, pose[ch + 1]))
            _p.resetJointState(fixed, jn[CH2JOINT[ch]], math.radians(v))
        cu, chh, air = gait.foot_targets(ph)[0]
        if air:
            continue
        hp = _p.getLinkState(fixed, ln["hip_fl_link"])[0]
        pos, orn = _p.getLinkState(fixed, ln["tibia_fl_link"])[:2]
        f = _p.multiplyTransforms(pos, orn, (0, 0, -gait.TIBIA / 1000.0), (0, 0, 0, 1))[0]
        worst_u = max(worst_u, abs((f[0] - hp[0]) * 1000 - cu))
        worst_h = max(worst_h, abs((hp[2] - f[2]) * 1000 - chh))
    _p.disconnect()
    print(f"planted foot vs target: max u error {worst_u:.1f} mm, h error {worst_h:.2f} mm")
    # 20 mm of slack covers the two reach-clamped samples; a mirrored fore-aft
    # shows up here as ~190 mm, so this is a wide gate that still catches it.
    if worst_u > 20.0 or worst_h > 6.0:
        print("FAIL planted foot does not reach its target")
        fails += 1

    # 4. The asymmetry has to survive into the sim, not be smoothed away.
    one_sided = [ch for ch in (0, 3, 6, 9)
                 if min(abs(v) for v in SERVO_LIMIT[ch]) < 2.0]
    print(f"hips with travel on one side only: {one_sided}  (expect [0, 6])")
    if sorted(one_sided) != [0, 6]:
        print("FAIL hip asymmetry not detected")
        fails += 1

    # 5. Mass sanity - the URDF was never weighed, so say so loudly.
    urdf = (Path(__file__).parent / "urdf" / "pavlov_mg995.urdf").read_text()
    masses = [float(m) for m in __import__("re").findall(r'mass value="([^"]+)"', urdf)]
    zero = sum(1 for m in masses if m == 0.0)
    print(f"urdf total mass {sum(masses):.3f} kg across {len(masses)} links, "
          f"{zero} of them zero-mass")
    if zero:
        print("WARN zero-mass links make contact physics unreliable - needs real weights")

    print(f"\nFAILURES: {fails}")
    return fails


if __name__ == "__main__":
    sys.exit(1 if _check() else 0)
