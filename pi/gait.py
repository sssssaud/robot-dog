#!/usr/bin/env python3
"""
gait.py - static crawl walk for RoboDog (Pi + PCA9685).

Port of the verified firmware gait. It is a *static* walk: never more than one
foot leaves the ground, so it needs no balance feedback - the three planted
feet always form a support triangle under the body.

Logical angles only; main.set_servo() applies invert + trim per channel.

    ./.venv/bin/python gait.py --dry             # no hardware: print + self-check
    ./.venv/bin/python gait.py --steps 1         # ONE cycle on the real dog
    ./.venv/bin/python gait.py --steps 4 --back
    ./.venv/bin/python gait.py --turn left

Tune without editing code: drop a gait.json next to this file, e.g.
    {"stepLen": 22, "lift": 30, "roll": 12, "standKnee": 14, "tPhase": 0.25}
"""

import argparse
import json
import math
import threading
import time
import sys
from pathlib import Path

HERE = Path(__file__).parent

# channel map, straight out of calibration.json / main.py
#            HIP  UPP  LOW      (= roll, pitch, knee)
LEG_CH = {
    0: (0, 1, 2),      # FL
    1: (3, 4, 5),      # FR
    2: (6, 7, 8),      # BL
    3: (9, 10, 11),    # BR
}
NAME = {0: "FL", 1: "FR", 2: "BL", 3: "BR"}

# one leg at a time, diagonally alternating: FL -> BR -> FR -> BL
CRAWL_ORDER = (0, 3, 1, 2)

# Lean sign per side. Combined with invert[] on the right-hand channels this
# tips the body toward one side instead of splaying both legs outward.
LEFT_LEGS = (0, 2)

ANGLE_MIN, ANGLE_MAX = 20.0, 160.0

# Per-channel neutral: the logical angle at which that joint sits in the
# standing pose. It is NOT 90 - every channel has its own, decided by where
# its horn happened to be fitted. That angle is calibration.json's "center":
# centre IS the standing pose for this dog, so there is no second file to keep
# in sync. Re-centre a leg in the calibrate UI, hit save, and the gait sees it.
NEUTRAL = [90.0] * 12
LIMIT = [(ANGLE_MIN, ANGLE_MAX)] * 12
MEASURED = False
_cal_f = HERE / "calibration.json"


def reload_pose():
    """Neutrals and per-channel travel limits, both from calibration.json.

    gait.py cannot import main to reach main.LIMIT: main exits at import when
    the adafruit libs are absent, which is every machine that is not the Pi,
    and --dry has to work there.
    """
    global MEASURED
    if _cal_f.exists():
        for c in json.loads(_cal_f.read_text())["servos"]:
            NEUTRAL[c["ch"]] = float(c["center"])
            LIMIT[c["ch"]] = (float(c["min"]), float(c["max"]))
        MEASURED = True
    return NEUTRAL

G = {
    "stepLen":   18.0,   # deg of hip swing per step
    "lift":      28.0,   # deg of knee lift to clear the ground
    "roll":      10.0,   # deg of body lean before a leg lifts
    "standPitch": 0.0,
    "standKnee": 10.0,   # slight crouch; 0 = locked straight
    "tPhase":     0.22,  # seconds per sub-move  (discrete crawl only)
    # ---- continuous trajectory gait (see pose_at) ----
    "swingWindow": 28.0,  # deg of SYMMETRIC thigh travel per leg; the stride
    "cycleHz":      0.6,  # full gait cycles per second
    "duty":        0.75,  # fraction of the cycle a foot spends on the ground
    "samples":       48,  # poses streamed to the servos per cycle
    # Which way a rising logical angle swings that thigh, per leg [FL,FR,BL,BR].
    # Depends on the servo's invert flag AND on which way its horn was fitted,
    # so it cannot be derived - it is measured once by watching the dog. Get one
    # leg wrong and it fights the other three: the gait runs clean and the dog
    # walks in place.
    "swingSign": [1, 1, 1, 1],
    # ---- IK gait (see ik_pose). Foot targets in mm, not joint degrees. ----
    "standHeight": 160.0,  # hip to foot, mm. 200 = straight leg, so this is the crouch
    "strideMm":    120.0,  # how far the foot travels fore-aft per cycle, mm
    "liftMm":       30.0,  # how high the foot clears the ground in swing, mm
}
_cfg = HERE / "gait.json"


def reload_cfg():
    """Re-read gait.json so tuning takes effect without a restart."""
    if _cfg.exists():
        G.update(json.loads(_cfg.read_text()))
    return G


reload_cfg()
reload_pose()


def lean_for(leg):
    return -1 if leg in LEFT_LEGS else +1


def set_leg(pose, leg, roll, pitch, knee):
    hip, upp, low = LEG_CH[leg]
    pose[hip] = _clamp(NEUTRAL[hip] + roll, hip)
    pose[upp] = _clamp(NEUTRAL[upp] + pitch, upp)
    pose[low] = _clamp(NEUTRAL[low] + knee, low)


def _clamp(a, ch):
    lo, hi = LIMIT[ch]
    return max(lo, min(hi, a))


def stance():
    pose = list(NEUTRAL)
    for leg in range(4):
        set_leg(pose, leg, 0.0, G["standPitch"], G["standKnee"])
    return pose


def feet_up(pose):
    """Legs whose knee is lifted clear of the stance crouch."""
    return [leg for leg in range(4)
            if pose[LEG_CH[leg][2]] < NEUTRAL[LEG_CH[leg][2]] + G["standKnee"] - 1e-9]


def crawl_frames(direction=+1, turn=False):
    """Build one full cycle as a list of (tag, 12-angle pose)."""
    pose = stance()
    out = []

    def emit(tag):
        out.append((tag, list(pose)))

    for leg in CRAWL_ORDER:
        # a turn walks the left legs backward and the right legs forward
        d = -direction if (turn and leg in LEFT_LEGS) else direction
        step = G["stepLen"] * d * G["swingSign"][leg]
        ln = lean_for(leg) * G["roll"]

        # 1. shift weight off the leg that is about to move. All four hips get
        #    the SAME logical angle; invert[] on the right-hand channels turns
        #    that into one body-wide lean away from the leg about to lift.
        for L in range(4):
            ch = LEG_CH[L][0]
            pose[ch] = _clamp(NEUTRAL[ch] + ln, ch)
        emit(f"{NAME[leg]}-shift")

        # 2. lift  3. swing  4. place
        set_leg(pose, leg, ln, G["standPitch"], G["standKnee"] - G["lift"])
        emit(f"{NAME[leg]}-lift")
        set_leg(pose, leg, ln, G["standPitch"] + step, G["standKnee"] - G["lift"])
        emit(f"{NAME[leg]}-swing")
        set_leg(pose, leg, ln, G["standPitch"] + step, G["standKnee"])
        emit(f"{NAME[leg]}-place")

    # 5. all four feet planted: sweep every hip back to stance. The feet cannot
    #    slide, so this is what actually drags the body forward.
    for L in range(4):
        set_leg(pose, L, 0.0, G["standPitch"], G["standKnee"])
    emit("body-pull")
    return out


# ------------------------------------------------------- continuous trajectory
#
# The crawl above walks the dog through 17 discrete poses and its stride is
# pinned at 7 deg. Not because the servos lack travel - FL has 138 deg of it -
# but because the thigh swing is ONE-SIDED (base -> base+step -> back) and
# `standPitch` is a single global number, so the stride is capped by whichever
# thigh has the least room on one side of its own centre. ch7 BL sits exactly ON
# its max, which is a cap of zero in that direction.
#
# This gait gives every thigh a SYMMETRIC window of `swingWindow` deg and slides
# that window into the travel the channel actually has, instead of shrinking it.
# The cost is real and not free: a thigh whose centre sits at a limit has to
# STAND up to W/2 off its calibrated centre, so the standing attitude changes.
# check() prints the per-leg shift so the trade is visible before anything moves.


def usable_window():
    """`swingWindow`, clamped to what the tightest thigh can actually travel.

    All four legs get the same window or the dog yaws instead of walking, so the
    window is the one the worst leg can manage - asking for more silently buys
    nothing. Returns (window, worst leg's total travel).
    """
    room = min(LIMIT[LEG_CH[L][1]][1] - LIMIT[LEG_CH[L][1]][0] for L in range(4))
    return min(float(G["swingWindow"]), room), room


def thigh_bases():
    """Thigh angle each leg's swing window is centred on, and how far that moved.

    Slid, not shrunk: the window keeps its full width and moves inside the
    channel's range, so stride is preserved and the standing angle pays instead.
    Returns (bases, shift) with shift[L] = bases[L] - that thigh's centre.
    """
    W, _ = usable_window()
    bases, shift = [], []
    for L in range(4):
        ch = LEG_CH[L][1]
        lo, hi = LIMIT[ch]
        b = max(lo + W / 2.0, min(hi - W / 2.0, NEUTRAL[ch]))
        bases.append(b)
        shift.append(b - NEUTRAL[ch])
    return bases, shift


def phase_off(leg):
    """Phase at which this leg's swing begins.

    Legs lift in CRAWL_ORDER, spaced to tile the cycle. At duty 0.75 that is
    exactly one foot in the air at a time; raise duty and there are gaps with
    all four down (harmless), lower it and swings overlap - two feet up, which
    check() fails because this gait has no balance feedback to survive it.
    """
    i = CRAWL_ORDER.index(leg)
    return (float(G["duty"]) - i * (1.0 - float(G["duty"]))) % 1.0


def traj_stance():
    """Mid-window standing pose for this gait.

    Deliberately NOT stance(): the swing windows are slid off centre, so the two
    gaits genuinely stand at different thigh angles. Mixing them up is how you
    get a lurch at the hand-off.
    """
    bases, _ = thigh_bases()
    pose = list(NEUTRAL)
    for L in range(4):
        hip, upp, low = LEG_CH[L]
        pose[hip] = _clamp(NEUTRAL[hip], hip)
        pose[upp] = _clamp(bases[L], upp)
        pose[low] = _clamp(NEUTRAL[low] + G["standKnee"], low)
    return pose


def pose_at(phase, direction=+1, turn=False):
    """The 12-angle pose at one point in the cycle. Only phase % 1 matters, so a
    caller can just keep adding to it forever.

    There is no direction=0 here on purpose - a caller that wants the dog to
    stop asks for traj_stance(), so "standing" is one pose and not two code
    paths that can disagree about it.
    """
    W, _ = usable_window()
    bases, _sh = thigh_bases()
    duty = float(G["duty"])
    pose = list(NEUTRAL)

    # One body-wide lean shared by all four hips, heaviest over the side that
    # has to carry while the opposite leg is in the air. Smooth by construction:
    # the stepped lean is what made the discrete crawl lurch between sub-moves.
    ln = -float(G["roll"]) * math.cos(2.0 * math.pi * (phase % 1.0))

    for L in range(4):
        hip, upp, low = LEG_CH[L]
        p = (phase + phase_off(L)) % 1.0
        d = -direction if (turn and L in LEFT_LEGS) else direction

        if p < duty:                 # stance: foot planted, body rides over it
            s = 1.0 - 2.0 * (p / duty)
            knee = float(G["standKnee"])
        else:                        # swing: foot in the air on its way forward
            u = (p - duty) / (1.0 - duty)
            s = -1.0 + 2.0 * u
            knee = float(G["standKnee"]) - float(G["lift"]) * math.sin(math.pi * u)

        pose[hip] = _clamp(NEUTRAL[hip] + ln, hip)
        pose[upp] = _clamp(bases[L] + s * (W / 2.0) * G["swingSign"][L] * d, upp)
        pose[low] = _clamp(NEUTRAL[low] + knee, low)
    return pose


def leg_phase(phase):
    """Per-leg (own phase, in_air) - for a UI that wants to show the gait."""
    duty = float(G["duty"])
    out = []
    for L in range(4):
        p = (phase + phase_off(L)) % 1.0
        out.append((p, p >= duty))
    return out


# ------------------------------------------------------------ foot-space (IK)
#
# Everything above drives JOINT angles: the thigh sweeps a fixed arc at a fixed
# knee angle. Two things follow from that and both are visible on the hardware.
# A "stance" is just every joint parked on its own centre, which on this dog is
# a 97%-extended leg with the knee resting on its mechanical stop - no crouch,
# no leverage. And because the thigh sweeps an arc, a planted foot is lowest at
# mid-stance, so the body rises at both ends of every step: ~31 mm at a 66 deg
# window.
#
# Driving FOOT POSITION instead removes both. The foot gets a target (u, h) and
# the knee and thigh are solved together, so the stance is a real crouch and the
# stance sweep is a straight line at constant height - zero bob, measured. It
# also makes stride a distance in mm instead of an angle whose reach depends on
# how extended the leg happens to be.
#
# The leg->servo mapping below is DERIVED, not dialled in:
#   * joints are direct-drive, so 1 logical degree = 1 physical degree
#   * every knee's centre sits on its own max, and lift reaches down by
#     SUBTRACTING from centre - which fixes the direction: centre is the
#     straightest the knee goes, and the URDF's straightest is -30 deg
#   * a foot under its hip needs knee = -2 x thigh, so thigh = +15 deg
#   * legs hang vertical at rest, so hip roll = 0
#   * the thigh signs are swingSign NEGATED. swingSign was measured on the real
#     dog (FL runs backwards - that was the walk-on-the-spot bug), and it says
#     which way the LOGICAL angle must move to throw a foot forward; a positive
#     PHYSICAL thigh angle moves the foot backward here, so the two are opposite.

FEMUR = 100.0   # mm, urdf knee origin
TIBIA = 100.0   # mm, urdf foot origin
STAND = {"hip": 0.0, "upp": 15.0, "low": -30.0}     # physical angle at centre
ROLE = ("hip", "upp", "low")


def sign_of(ch):
    """Which way a rising logical angle moves that joint, physically."""
    if ch % 3 == 1:                       # thigh: swingSign, negated
        return -G["swingSign"][ch // 3]
    return 1                              # hip and knee


def ik(u, h):
    """Foot target -> (thigh, knee) physical degrees.

    u is how far forward of the hip the foot sits, h how far below it, both mm.
    Out-of-reach targets come back clamped to the straightest the leg can do
    rather than raising, so a bad gait parameter sags the stance instead of
    throwing an exception mid-stride.
    """
    c = (u * u + h * h - FEMUR * FEMUR - TIBIA * TIBIA) / (2 * FEMUR * TIBIA)
    k = -math.acos(max(-1.0, min(1.0, c)))           # knee folds backward
    a = math.atan2(u, h) - math.atan2(TIBIA * math.sin(k), FEMUR + TIBIA * math.cos(k))
    return math.degrees(a), math.degrees(k)


def to_logical(ch, physical):
    """Physical joint degrees -> the logical angle main.set_servo() wants."""
    return NEUTRAL[ch] + sign_of(ch) * (physical - STAND[ROLE[ch % 3]])


def foot_targets(phase, direction=+1, turn=False):
    """Per-leg (u, h) foot target, mm, plus which feet are in the air.

    Stance is a straight line at constant h - that is what kills the bob.
    Swing lifts the foot on a sine and carries it back to the front.
    """
    S, H, LFT = float(G["strideMm"]), float(G["standHeight"]), float(G["liftMm"])
    duty = float(G["duty"])

    # Fore-aft weight shift. With the feet under the hips and the centre of mass
    # at the body centre, the margin to the support triangle is EXACTLY 0.00 mm
    # for all four swing legs - the dog is on a knife edge the instant a foot
    # leaves the ground, which is why it has always needed a hand. Leaning the
    # body sideways is the usual cure and is not available here: ch0 and ch6 sit
    # on their limits, so `roll` is pinned at 0.
    #
    # Moving the body BACK over its feet buys margin for a FRONT swing leg and
    # loses it for a REAR one, so the shift has to follow the swing schedule.
    # A leg is airborne while (phase + phase_off) % 1 >= duty, which with
    # phase_off = [.75, .25, 0, .5] gives the swing WINDOWS FL [0,.25),
    # BR [.25,.5), FR [.5,.75), BL [.75,1) - front, rear, front, rear - whose
    # MIDPOINTS are .125, .375, .625, .875. The shift has to peak at those
    # midpoints, so it is sin(4*pi*phase), not cos: cos puts its extremes on
    # the handovers at 0, .25, .5, .75, where a front and a rear leg trade
    # places and want opposite shifts. That costs margin instead of buying it
    # - measured, cos(4*pi*p) at A=20 made the worst margin -11.71 mm where
    # doing nothing scored 0.00.
    #
    # Adding the same offset to every foot translates the body, so this needs
    # only the thighs - no hip travel, which ch0 and ch6 do not have.
    #
    # MEASURED: this does not rescue the margin, and comShiftMm ships at 0.
    # The limiting edge is always a DIAGONAL of the support triangle, and for a
    # rectangular footprint with the mass at the body centre every diagonal
    # passes through that centre - hence the exact 0.00 mm. Worse, the required
    # direction FLIPS discontinuously at each handover: at phase .245 the front
    # FL is still up and wants the body back, at .250 the rear BR is up and
    # wants it forward. No smooth periodic shift can serve both, so the margin
    # at every handover stays ~0 whatever the amplitude. A constant diagonal
    # stance skew fails for the same reason (all four margins reduce to two
    # diagonal sums, and lifting FL and lifting BR want opposite signs of the
    # same sum - both skew directions measured -12.33 mm at 20 mm). Raising
    # duty to open a four-footed window is worse still (-10.08 mm at .80,
    # -25.02 at .90) because the longer stance leaves the planted feet at more
    # extreme positions when one lifts.
    #
    # The knob stays because a static margin ignores momentum and the real dog
    # may yet use it; the conclusion is that this gait is geometrically
    # marginal and needs the IMU loop, not a different gait.
    shift = float(G.get("comShiftMm", 0.0)) * math.sin(4.0 * math.pi * (phase % 1.0))

    out = []
    for L in range(4):
        p = (phase + phase_off(L)) % 1.0
        d = -direction if (turn and L in LEFT_LEGS) else direction
        if p < duty:                      # planted: foot travels back, body rides forward
            u, h, air = (S / 2) * (1 - 2 * (p / duty)), H, False
        else:                             # in the air: back to the front, lifted
            t = (p - duty) / (1.0 - duty)
            u, h, air = -S / 2 + S * t, H - LFT * math.sin(math.pi * t), True
        # shift is a body translation, so it is not flipped per leg like u is
        out.append((u * d + shift, h, air))
    return out


def ik_pose(phase, direction=+1, turn=False):
    """The 12-angle pose for one point in the cycle, solved in foot space."""
    pose = list(NEUTRAL)
    ln = -float(G["roll"]) * math.cos(2.0 * math.pi * (phase % 1.0))
    for L, (u, h, _air) in enumerate(foot_targets(phase, direction, turn)):
        hip, upp, low = LEG_CH[L]
        a, k = ik(u, h)
        pose[hip] = _clamp(NEUTRAL[hip] + ln, hip)
        pose[upp] = _clamp(to_logical(upp, a), upp)
        pose[low] = _clamp(to_logical(low, k), low)
    return pose


def ik_stance():
    """Feet straight under the hips at standHeight. No lean, nothing lifted."""
    pose = list(NEUTRAL)
    a, k = ik(0.0, float(G["standHeight"]))
    for L in range(4):
        hip, upp, low = LEG_CH[L]
        pose[hip] = _clamp(NEUTRAL[hip], hip)
        pose[upp] = _clamp(to_logical(upp, a), upp)
        pose[low] = _clamp(to_logical(low, k), low)
    return pose


def ik_air(phase):
    """Which legs are in the air - for a UI, and for the self-check."""
    return [L for L, (_u, _h, air) in enumerate(foot_targets(phase)) if air]


# ---------------------------------------------------------------- self-check

def check():
    """Assert the static-walk invariants. No hardware needed."""
    fails = []
    if not MEASURED:
        print("  WARN calibration.json missing - neutrals are the 90 placeholder,")
        print("       so these frames describe no pose the dog can hold.\n")
    for label, frames in (
        ("crawl fwd",  crawl_frames(+1)),
        ("crawl back", crawl_frames(-1)),
        ("turn left",  crawl_frames(+1, turn=True)),
        ("turn right", crawl_frames(-1, turn=True)),
    ):
        worst = max(len(feet_up(p)) for _, p in frames)
        if worst > 1:
            fails.append(f"{label}: {worst} feet off the ground at once")

        for tag, p in frames:
            bad = [i for i, a in enumerate(p) if not LIMIT[i][0] <= a <= LIMIT[i][1]]
            if bad:
                fails.append(f"{label}/{tag}: channels {bad} out of range")

        if frames[-1][1] != stance():
            fails.append(f"{label}: cycle does not close back to stance")

        for tag, p in frames:
            if not tag.endswith("-shift"):
                continue
            # each hip leans by the same OFFSET; the absolute angles differ
            # because each channel has its own neutral
            offs = [p[LEG_CH[L][0]] - NEUTRAL[LEG_CH[L][0]] for L in range(4)]
            if len(set(round(o, 6) for o in offs)) != 1:
                fails.append(f"{label}/{tag}: hips splayed {offs}, not one lean")
            hips = [NEUTRAL[LEG_CH[0][0]] + offs[0]]
            L0 = [L for L in range(4) if NAME[L] == tag.split("-")[0]][0]
            ch0 = LEG_CH[0][0]
            want = _clamp(NEUTRAL[ch0] + lean_for(L0) * G["roll"], ch0)
            if hips[0] != want:
                fails.append(f"{label}/{tag}: lean {hips[0]} should be {want}")

        # roll 0 is a legitimate setting - it is how you walk with a dead hip
        # servo, since then no hip ever has to move. Asserting the lean shifts
        # would fail the whole self-check for a configuration that is fine.
        if G["roll"]:
            leans = [p[LEG_CH[0][0]] for t, p in frames if t.endswith("-shift")]
            if len(set(leans)) < 2:
                fails.append(f"{label}: lean never shifts ({leans})")

        stepped = {n.split("-")[0] for n, _ in frames if n.endswith("-swing")}
        if stepped != set(NAME.values()):
            fails.append(f"{label}: only {sorted(stepped)} stepped")

        print(f"  ok   {label:11s} frames={len(frames):3d}  max_feet_up={worst}")

    # Forward progress: before the body-pull every thigh must have advanced, each
    # measured in ITS OWN swing direction. Without the swingSign term a leg whose
    # horn runs backwards reads as a regression, and - the case that actually bit
    # us - a leg clamped flat against a limit reads as fine while contributing no
    # travel at all. Both end the same way: the dog walks on the spot.
    pre = crawl_frames(+1)[-2][1]
    stalled = []
    for L in range(4):
        ch = LEG_CH[L][1]
        base = NEUTRAL[ch] + G["standPitch"]
        if (pre[ch] - base) * G["swingSign"][L] <= 0:
            stalled.append(f"{NAME[L]}({pre[ch]:g} from {base:g}, "
                           f"sign {G['swingSign'][L]:+d})")
    if stalled:
        fails.append("hips with no forward travel: " + ", ".join(stalled))
    else:
        print("  ok   all four hips advanced before body-pull: "
              + " ".join(f"{NAME[L]}{pre[LEG_CH[L][1]] - NEUTRAL[LEG_CH[L][1]] - G['standPitch']:+g}"
                         for L in range(4)))

    # ---- continuous trajectory gait -----------------------------------------
    W, room = usable_window()
    bases, shift = thigh_bases()
    if W < float(G["swingWindow"]) - 1e-9:
        print(f"  note swingWindow {G['swingWindow']:g} clamped to {W:g} - the "
              f"tightest thigh only has {room:g} deg of travel")
    print(f"  info traj window {W:g} deg, thigh bases "
          + " ".join(f"{NAME[L]}={bases[L]:g}({shift[L]:+.0f})" for L in range(4))
          + "   (+/- = how far that thigh STANDS off its calibrated centre)")

    samp = [(f"{k / 64:.3f}", pose_at(k / 64.0)) for k in range(64)]

    worst = max(len(feet_up(p)) for _, p in samp)
    if worst > 1:
        fails.append(f"traj: {worst} feet off the ground at once "
                     f"(duty {G['duty']:g} - raise it toward 0.75)")

    for tag, p in samp:
        bad = [i for i, a in enumerate(p)
               if not LIMIT[i][0] - 1e-6 <= a <= LIMIT[i][1] + 1e-6]
        if bad:
            fails.append(f"traj/{tag}: channels {bad} out of range")
            break

    for tag, p in samp:
        offs = [round(p[LEG_CH[L][0]] - NEUTRAL[LEG_CH[L][0]], 6) for L in range(4)]
        if len(set(offs)) != 1:
            fails.append(f"traj/{tag}: hips splayed {offs}, not one body lean")
            break

    # Every thigh must sweep the whole window. A leg that sweeps less than the
    # others contributes less stride and the dog turns instead of walking - the
    # same failure as the swingSign bug, just quieter.
    for L in range(4):
        ch = LEG_CH[L][1]
        got = max(p[ch] for _, p in samp) - min(p[ch] for _, p in samp)
        if got < W - 0.5:
            fails.append(f"traj: {NAME[L]} thigh swept {got:.1f} of {W:g} deg")

    air = {}
    for tag, p in samp:
        for L in feet_up(p):
            air[NAME[L]] = air.get(NAME[L], 0) + 1
    if set(air) != set(NAME.values()):
        fails.append(f"traj: only {sorted(air)} ever leave the ground")
    else:
        print("  ok   traj: one foot up at a time, all four swing, "
              + " ".join(f"{k}{v}" for k, v in sorted(air.items()))
              + f" samples of {len(samp)}")

    # ---- IK foot-space gait --------------------------------------------------
    H, S, LFT = float(G["standHeight"]), float(G["strideMm"]), float(G["liftMm"])
    reach = FEMUR + TIBIA

    def fk(a, k):
        """(thigh, knee) physical degrees -> (u, h) mm. The inverse of ik()."""
        ar, kr = math.radians(a), math.radians(a + k)
        return (FEMUR * math.sin(ar) + TIBIA * math.sin(kr),
                FEMUR * math.cos(ar) + TIBIA * math.cos(kr))

    st_a, st_k = ik(0.0, H)
    su, sh = fk(st_a, st_k)
    print(f"  info ik stance h {H:g}mm ({100 * H / reach:.0f}% extended)"
          f"  thigh {st_a:+.1f} knee {st_k:+.1f}"
          f"  -> foot ({su:+.1f},{sh:.1f})mm"
          f"  stride {S:g}mm lift {LFT:g}mm")

    if math.hypot(S / 2, H) > reach - 1:
        fails.append(f"ik: half a {S:g}mm stride at h {H:g} needs "
                     f"{math.hypot(S/2, H):.0f}mm of a {reach:.0f}mm leg - out of reach")

    # The whole point of foot space: a planted foot holds ONE height all through
    # stance. If this drifts the body bobs, which is what the joint gait did.
    planted, lifted = [], []
    rt_bad = None
    for n in range(97):
        for u, h, air in foot_targets(n / 96.0):
            a, k = ik(u, h)
            gu, gh = fk(a, k)
            if rt_bad is None and (abs(gu - u) > 0.5 or abs(gh - h) > 0.5):
                rt_bad = f"({u:.0f},{h:.0f}) came back ({gu:.0f},{gh:.0f})"
            (lifted if air else planted).append(gh)
    if rt_bad:
        fails.append("ik: foot target not reachable - " + rt_bad)
    if planted:
        bob = max(planted) - min(planted)
        if bob > 1.0:
            fails.append(f"ik: planted foot moves {bob:.1f}mm vertically through stance"
                         f" - lower standHeight or shorten strideMm")
        else:
            print(f"  ok   ik stance flat: planted foot within {bob:.2f}mm "
                  f"over {len(planted)} samples")
    if lifted:
        print(f"  ok   ik swing clears {H - min(lifted):.0f}mm (liftMm {LFT:g})")

    worst = max(len(ik_air(n / 64.0)) for n in range(64))
    if worst > 1:
        fails.append(f"ik: {worst} feet off the ground at once (duty {G['duty']:g})")

    for n in range(64):
        pz = ik_pose(n / 64.0)
        bad = [i for i, v in enumerate(pz)
               if not LIMIT[i][0] - 1e-6 <= v <= LIMIT[i][1] + 1e-6]
        if bad:
            fails.append(f"ik/{n/64:.3f}: channels {bad} out of range")
            break
        offs = [round(pz[LEG_CH[L][0]] - NEUTRAL[LEG_CH[L][0]], 6) for L in range(4)]
        if len(set(offs)) != 1:
            fails.append(f"ik/{n/64:.3f}: hips splayed {offs}, not one body lean")
            break

    # Every leg must drag the body the SAME way - that is the swingSign bug, and
    # this is the check that catches it. Comparing the four legs at one instant
    # would be wrong: a crawl phase-offsets them on purpose, so their feet are
    # meant to sit at different points. What has to agree is the DIRECTION each
    # foot travels during its own stance.
    sweeps = []
    for L in range(4):
        own = [foot_targets((n / 240.0 - phase_off(L)) % 1.0)[L][0] for n in range(181)]
        own = own[:int(180 * float(G["duty"]))]           # that leg's stance only
        sweeps.append(own[-1] - own[0])
    if not (all(d < -2 for d in sweeps) or all(d > 2 for d in sweeps)):
        fails.append("ik: legs sweep opposite ways through stance, so they fight - "
                     + " ".join(f"{NAME[L]}{sweeps[L]:+.0f}" for L in range(4)))
    else:
        print("  ok   ik stance sweep agrees on all four: "
              + " ".join(f"{NAME[L]}{sweeps[L]:+.0f}" for L in range(4)) + "mm")

    seen = {}
    for n in range(64):
        for L in ik_air(n / 64.0):
            seen[NAME[L]] = seen.get(NAME[L], 0) + 1
    if set(seen) != set(NAME.values()):
        fails.append(f"ik: only {sorted(seen)} ever leave the ground")
    else:
        print("  ok   ik all four swing: " + " ".join(f"{k}{v}" for k, v in sorted(seen.items())))

    print(f"\nFAILURES: {len(fails)}")
    for f in fails:
        print("  FAIL", f)
    return not fails


def headroom():
    """Print what is pinning each gait parameter, and by how much.

    Every tunable is bounded by whichever channel runs out of travel first, and
    with these horns that is nearly always a channel whose centre got fitted at
    the end of its range instead of the middle. Naming the binding channel turns
    "re-seat the horns" from a vague chore into a short, targeted list.
    """
    sp, sg = G["standPitch"], G["swingSign"]
    rows = []

    # stepLen: each thigh swings from ctr+standPitch in its own direction.
    lim = []
    for L in range(4):
        ch = LEG_CH[L][1]
        lo, hi = LIMIT[ch]
        base = NEUTRAL[ch] + sp
        lim.append(((hi - base) if sg[L] > 0 else (base - lo), ch, NAME[L]))
    rows.append(("stepLen", G["stepLen"], min(lim)))

    # roll: every hip takes ctr +/- roll, so the tighter side binds.
    lim = [(min(LIMIT[LEG_CH[L][0]][1] - NEUTRAL[LEG_CH[L][0]],
                NEUTRAL[LEG_CH[L][0]] - LIMIT[LEG_CH[L][0]][0]),
            LEG_CH[L][0], NAME[L]) for L in range(4)]
    rows.append(("roll", G["roll"], min(lim)))

    # standKnee raises the knee off its centre; lift drops it from there.
    lim = [(LIMIT[LEG_CH[L][2]][1] - NEUTRAL[LEG_CH[L][2]], LEG_CH[L][2], NAME[L])
           for L in range(4)]
    rows.append(("standKnee", G["standKnee"], min(lim)))
    lim = [(NEUTRAL[LEG_CH[L][2]] + G["standKnee"] - LIMIT[LEG_CH[L][2]][0],
            LEG_CH[L][2], NAME[L]) for L in range(4)]
    rows.append(("lift", G["lift"], min(lim)))

    # swingWindow is what the trajectory gait actually strides on. Two caps
    # matter and they are different numbers: the widest window that fits at all,
    # and the widest that fits WITHOUT shoving a thigh off its standing angle.
    # The second is the one you want - stance shift is what makes a leg carry
    # weight at an angle it was never calibrated for.
    free = min(min(NEUTRAL[LEG_CH[L][1]] - LIMIT[LEG_CH[L][1]][0],
                   LIMIT[LEG_CH[L][1]][1] - NEUTRAL[LEG_CH[L][1]]) for L in range(4))
    hard = min(LIMIT[LEG_CH[L][1]][1] - LIMIT[LEG_CH[L][1]][0] for L in range(4))
    tight = min(range(4), key=lambda L: min(
        NEUTRAL[LEG_CH[L][1]] - LIMIT[LEG_CH[L][1]][0],
        LIMIT[LEG_CH[L][1]][1] - NEUTRAL[LEG_CH[L][1]]))
    print(f"  swingWindow  now {G['swingWindow']:g}"
          f"   no-shift max {2 * free:g} (ch{LEG_CH[tight][1]} {NAME[tight]})"
          f"   hard max {hard:g}\n")

    print(f"  {'param':<10} {'now':>6} {'max':>6}   pinned by")
    for name, now, (room, ch, leg) in rows:
        flag = "  <-- MAXED" if now >= room - 1e-9 else ""
        print(f"  {name:<10} {now:>6g} {room:>6g}   ch{ch} {leg}"
              f" (ctr {NEUTRAL[ch]:g} in {LIMIT[ch][0]:g}-{LIMIT[ch][1]:g}){flag}")
    print("\n  A channel whose ctr sits ON a limit has zero travel that way.")
    print("  Re-seat that horn so standing lands mid-range and the cap lifts.")


# ---------------------------------------------------------------- live drive

ABORT = threading.Event()   # set it to cut a walk short; walk() still ends in stance

BUS_RETRY = 8   # consecutive failed I2C writes before stream() gives up

# Live control for the continuous gait, read fresh on every sample so a UI can
# change speed, direction or turn mid-stride without restarting anything.
#   dir  -1 back / 0 stand / +1 forward      turn  -1 right / 0 none / +1 left
CTL = {"hz": 0.6, "dir": 0, "turn": 0, "stop": False}


def stream(dog, ctl=CTL, log=print, max_cycles=None, idle_relax=60.0,
           on_sample=None):
    """Drive the continuous trajectory, re-reading `ctl` every sample.

    dir 0 and turn 0 means stand: the phase stops and the dog eases to
    traj_stance(), so "stopped" is one known pose rather than wherever the clock
    happened to be - which could be with a foot still in the air.

    idle_relax cuts PWM after that many seconds of standing still. These servos
    report nothing back, so a knee holding the body at an angle it has no torque
    for draws stall current the entire time it is energised - that is what cooked
    ch8 and ch11. The legs WILL drop when it fires, so a UI must show it coming.
    """
    reload_cfg()
    n = max(8, int(G["samples"]))
    phase, done, late, limp, cyc, errs = 0.0, 0.0, 0, False, 0, 0
    reason = "done"
    standing = None          # None = not yet eased in
    idle_since = time.monotonic()

    try:
        while not ctl.get("stop") and not ABORT.is_set():
            if getattr(dog, "estop_active", bool)():
                log("estop latched - not driving")
                reason = "estop"
                break

            d, t = int(ctl.get("dir", 0)), int(ctl.get("turn", 0))
            if t:
                dd, tt = (1 if t > 0 else -1), True
            else:
                dd, tt = d, False

            if dd == 0:
                if standing is not True:
                    log("easing to stance")
                    dog.move_to_pose(ik_stance(), duration_s=1.0, steps=30)
                    phase, standing, limp = 0.0, True, False
                    idle_since = time.monotonic()
                if not limp and time.monotonic() - idle_since > idle_relax:
                    log(f"idle {idle_relax:.0f}s - relaxing so nothing cooks")
                    dog.relax()
                    limp = True
                time.sleep(0.05)
                if on_sample:
                    on_sample(phase, limp)
                continue

            if standing is not True and standing is not False:
                ease_in(dog, log)      # first entry: centres first, then stance
            standing, limp = False, False
            idle_since = time.monotonic()

            hz = max(0.05, float(ctl.get("hz", G["cycleHz"])))
            dt = 1.0 / (hz * n)
            t0 = time.monotonic()

            # A single I2C hiccup must not end the walk. The bus shares the
            # Pi's 3.3V rail with its pull-ups, so a servo current spike that
            # browns the Pi out shows up here as Errno 5 - transient if the
            # supply recovers, permanent if it does not.
            try:
                pose = ik_pose(phase, dd, tt)
                for ch in range(12):
                    dog.set_servo(ch, pose[ch])
                    dog.current_angle[ch] = pose[ch]
                errs = 0
            except OSError as e:
                errs += 1
                log(f"i2c write failed ({e}) - retry {errs}/{BUS_RETRY}")
                if errs >= BUS_RETRY:
                    log("!! bus down. Check the Pi's OWN 5V supply first: a "
                        "non-zero `vcgencmd get_throttled` means it is browning "
                        "out and taking the I2C pull-ups with it.")
                    reason = "bus"
                    break
                time.sleep(0.05)
                continue
            if on_sample:
                on_sample(phase, False)

            prev = phase
            phase = (phase + 1.0 / n) % 1.0
            if phase < prev:
                cyc += 1
                log(f"--- cycle {cyc}" + (f"/{max_cycles:g}" if max_cycles else "")
                    + f"  {hz:g} Hz")
            if max_cycles is not None:
                done += 1.0 / n
                if done >= max_cycles:
                    break

            slack = dt - (time.monotonic() - t0)
            if slack > 0:
                time.sleep(slack)
            else:
                late += 1
    except KeyboardInterrupt:
        log("interrupted")
        reason = "interrupted"
    finally:
        # Never leave a foot in the air, whatever happened above.
        if reason != "bus":
            log("returning to stance")
            try:
                dog.move_to_pose(ik_stance(), duration_s=1.0, steps=30)
            except OSError as e:
                log("could not return to stance:", e)
        if late:
            log(f"!! {late} samples ran late - drop cycleHz or samples in gait.json")
    return reason


def walk(dog, steps=3, direction=+1, turn=False, settle=1.5, log=print):
    """Drive an already-set-up dog module. Always ends back in stance."""
    reload_cfg()
    ABORT.clear()
    frames = crawl_frames(direction, turn)
    if settle:
        log(f"easing to stance ({settle}s)")
        dog.move_to_pose(stance(), duration_s=settle, steps=45)
    try:
        stopped = lambda: ABORT.is_set() or getattr(dog, "estop_active", bool)()
        for n in range(steps):
            if stopped():
                log("aborted")
                break
            log(f"--- cycle {n + 1}/{steps}")
            for tag, pose in frames:
                if stopped():
                    break
                dog.move_to_pose(pose, duration_s=G["tPhase"], steps=12)
    except KeyboardInterrupt:
        log("interrupted")
    finally:
        # never leave a leg in the air
        log("returning to stance")
        dog.move_to_pose(stance(), duration_s=1.0, steps=30)


def stand(seconds=10.0):
    """Hold the walking stance for a bounded time, then cut PWM.

    Bounded on purpose. These servos report nothing back, so a knee holding the
    body up at an angle it has no torque for draws stall current the whole time
    it is energised - that is what cooked ch8 and ch11. Standing is a timed
    pose, never a state the dog is left sitting in.
    """
    import main as dog
    dog.setup(center=False)
    reload_cfg()
    # traj_stance(), not stance(): the trajectory gait is what this dog walks
    # with, and its stance is the thigh bases. stance() adds standPitch, which
    # was tuned for the old one-sided crawl - holding one pose and walking from
    # a different one puts every thigh 7 deg out at the hand-off.
    print(f"centres -> stance, holding {seconds:.0f}s, then going limp")
    try:
        ease_in(dog)
        time.sleep(seconds)
    except KeyboardInterrupt:
        print("interrupted")
    finally:
        _shutdown(dog)


def center(seconds=10.0):
    """Drive every joint to its calibrated centre, hold, then cut PWM.

    The centres are the one pose this dog is known to hold: every knee sits on
    its mechanical stop there, so the structure carries the body and the servos
    hold almost nothing. Same bounded-hold rule as stand() - energised is never
    a resting state.
    """
    import main as dog
    dog.setup(center=False)
    print(f"-> centres, holding {seconds:.0f}s, then going limp")
    try:
        dog.move_to_pose(list(NEUTRAL), duration_s=1.5, steps=45)
        time.sleep(seconds)
    except KeyboardInterrupt:
        print("interrupted")
    finally:
        _shutdown(dog)


FRONT_CH = (0, 1, 2, 3, 4, 5)
REAR_CH = (6, 7, 8, 9, 10, 11)


def ramp(dog, targets, duration_s=1.2, steps=36):
    """Interpolate only the channels in `targets` ({ch: angle}).

    move_to_pose drives all twelve. Standing one end at a time needs half of
    them to hold still, and they do by themselves: the PCA9685 repeats its last
    pulse until it is told otherwise.
    """
    start = {ch: dog.current_angle[ch] for ch in targets}
    for s in range(1, steps + 1):
        t = s / steps
        for ch, end in targets.items():
            dog.set_servo(ch, int(start[ch] + (end - start[ch]) * t))
        time.sleep(duration_s / steps)
    for ch, end in targets.items():
        dog.current_angle[ch] = end


def ease_in(dog, log=print, settle=0.8, lie=145.0):
    """Limp -> centres -> back end -> front end, the way a real dog gets up.

    Three reasons it is not one move:
      - the legs are hanging limp, so the FIRST move is a snap from wherever
        gravity left them. The centres absorb it - a pose this dog is
        calibrated for and has held before.
      - standing both ends at once asks all twelve servos for their peak
        current in the same instant, which is exactly what the supply could
        not give. One end at a time halves that.
      - it is how the animal does it, which is what was asked for.

    The lying stage exists because the centres are the TALLEST the dog gets
    (193 mm, legs nearly straight). Going centres -> stance is going *down*,
    so raising the back end first only made the front look like it rose.
    Dropping both ends first gives the back something to rise from.
    """
    stance = ik_stance()
    keep = G["standHeight"]
    G["standHeight"] = lie
    low = ik_stance()
    G["standHeight"] = keep

    log("1/4 easing to centres")
    dog.move_to_pose(list(NEUTRAL), duration_s=1.5, steps=45)
    time.sleep(settle)
    log(f"2/4 lying down ({lie:.0f} mm)")
    dog.move_to_pose(low, duration_s=1.5, steps=45)
    time.sleep(settle)
    log(f"3/4 back end up ({lie:.0f} -> {keep:.0f} mm)")
    ramp(dog, {ch: stance[ch] for ch in REAR_CH})
    time.sleep(settle)
    log(f"4/4 front end up ({lie:.0f} -> {keep:.0f} mm)")
    ramp(dog, {ch: stance[ch] for ch in FRONT_CH})


def height_scan(hi=190.0, lo=155.0, step=5.0, hold=3.5):
    """Walk standHeight down a step at a time and hold, to find where the dog
    stops carrying itself.

    Crouching costs torque, it does not save it. With the foot under the hip the
    load line runs through the hip, so the hip carries almost no moment - but
    the knee sits off that line, and the further it sits the more torque it
    holds. Going 193 -> 160 mm more than doubles the knee's moment arm. At the
    centres the knee rests on its mechanical stop and the structure takes the
    load instead, which is why the dog stands there and sagged at 160.

    So the usable height is whatever the servos can actually hold, and that is
    measured, not calculated: this prints each height as it reaches it, and you
    say where it gave up.
    """
    import main as dog
    dog.setup(center=False)
    reload_cfg()
    keep = G["standHeight"]
    try:
        G["standHeight"] = hi
        ease_in(dog)
        h = hi
        while h >= lo - 1e-9:
            G["standHeight"] = h
            a, k = ik(0.0, h)
            arm = abs(FEMUR * math.sin(math.radians(a)))
            print(f"  h {h:5.0f} mm   thigh {a:+5.1f}  knee {k:+6.1f}  "
                  f"knee arm {arm:4.1f} mm  ({arm / 26.2:.2f}x of the centres)")
            dog.move_to_pose(ik_stance(), duration_s=0.8, steps=24)
            time.sleep(hold)
            h -= step
    except KeyboardInterrupt:
        print("interrupted")
    finally:
        G["standHeight"] = keep
        _shutdown(dog)


def _shutdown(dog):
    """Leave nothing energised. The PCA9685 repeats its last pulse forever, so
    a joint that cannot reach its commanded angle keeps pushing against its own
    stop until someone pulls the power. Every one-shot entry point ends here."""
    try:
        dog.relax()
    except Exception as e:
        print("!! relax failed - CUT THE PSU:", e)


def run(steps, direction=+1, turn=False):
    import main as dog
    # center=False: dog already stands in the calibrated stance. setup()'s
    # default centering drives all 12 servos to 90 and scrambles it. walk()
    # eases into stance itself, so the centering pass buys nothing anyway.
    dog.setup(center=False)
    print("hold the dog until it is steady")
    try:
        walk(dog, steps, direction, turn)
    finally:
        _shutdown(dog)


def run_traj(cycles, direction=+1, turn=False):
    """One-shot trajectory walk, then go limp. Mirrors run() for the old crawl."""
    import main as dog
    dog.setup(center=False)
    reload_cfg()
    ctl = {"hz": G["cycleHz"], "dir": direction, "stop": False,
           "turn": (1 if direction > 0 else -1) if turn else 0}
    print(f"hold the dog until it is steady - {cycles} cycles at "
          f"{G['cycleHz']:g} Hz, window {usable_window()[0]:g} deg")
    try:
        stream(dog, ctl, max_cycles=cycles)
    finally:
        _shutdown(dog)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry", action="store_true", help="no hardware: print frames + self-check")
    ap.add_argument("--steps", type=int, default=1, help="crawl cycles to walk")
    ap.add_argument("--back", action="store_true", help="walk backward")
    ap.add_argument("--turn", choices=("left", "right"), help="turn in place")
    ap.add_argument("--stand", type=float, metavar="SEC", nargs="?", const=10.0,
                    help="hold the walking stance SEC seconds (default 10), then go limp")
    ap.add_argument("--traj", type=float, metavar="CYCLES", nargs="?", const=4.0,
                    help="continuous trajectory gait for CYCLES cycles (default 4)")
    ap.add_argument("--center", type=float, metavar="SEC", nargs="?", const=10.0,
                    help="hold the calibrated centres SEC seconds (default 10), then go limp")
    ap.add_argument("--heightscan", action="store_true",
                    help="step standHeight down and hold, to find what it can carry")
    ap.add_argument("--headroom", action="store_true",
                    help="show what is pinning each gait parameter, then exit")
    a = ap.parse_args()

    direction = -1 if a.back else +1
    turn = a.turn is not None
    if a.turn == "right":
        direction = -1

    if a.dry:
        print("gait params:", G, "\n")
        for tag, pose in crawl_frames(direction, turn):
            up = feet_up(pose)
            cells = " ".join(f"{v:5.0f}" for v in pose)
            print(f"  {tag:12s} [{cells}]  up={[NAME[l] for l in up]}")
        print()
        sys.exit(0 if check() else 1)

    if a.headroom:
        print("gait params:", G, "\n")
        headroom()
        return

    if a.center is not None:
        center(a.center)
        return

    if a.heightscan:
        height_scan()
        return

    if a.traj is not None:
        run_traj(a.traj, direction, turn)
        return

    if a.stand is not None:
        stand(a.stand)
        return

    run(a.steps, direction, turn)


if __name__ == "__main__":
    main()
