#!/usr/bin/env python3
"""
RoboDog - stand up slowly

A trimmed-down, standalone version of main.py that does ONE thing:
brings the dog up into the standing pose with a slow, smooth motion.

Run with:
    uv run python stand.py

Optionally pass a duration (seconds) for how slow the rise should be:
    uv run python stand.py 4        # rise over 4 seconds
"""

import sys
import time
from estop import active as estop_active

# ---- hardware libraries ----
try:
    import board
    import busio
    from adafruit_servokit import ServoKit
except ImportError:
    raise SystemExit(
        "Hardware libraries not found.\n"
        "Run:  uv add adafruit-circuitpython-servokit"
    )

# ============================================================
#  CONFIG  -  keep these in sync with main.py
# ============================================================
N = 12                   # number of servos
SERVO_MIN_US = 500       # pulse width (us) for 0 degrees
SERVO_MAX_US = 2500      # pulse width (us) for 180 degrees

PCA_ADDR = 0x40          # PCA9685 I2C address

# Channel map (4 legs x 3 joints: hip / upper / lower)
FL_HIP, FL_UPP, FL_LOW = 0, 1, 2
FR_HIP, FR_UPP, FR_LOW = 3, 4, 5
BL_HIP, BL_UPP, BL_LOW = 6, 7, 8
BR_HIP, BR_UPP, BR_LOW = 9, 10, 11

# Calibration (same starting guess as main.py)
trim = [0] * 12
invert = [False, False, False,  True, True, True,   # FR mirrored
          False, False, False,  True, True, True]   # BR mirrored

# Standing pose. Raise STAND_UPP toward 105 if the dog sags.
STAND_HIP, STAND_UPP, STAND_LOW = 90, 90, 90

# How slow the rise is
DEFAULT_DURATION_S = 3.0     # a touch slower than main.py's 2.0
STEPS = 90                   # more steps = smoother

# ============================================================
#  STATE
# ============================================================
kit = None
current_angle = [90] * N     # assume servos start centered

# ============================================================
#  HELPERS
# ============================================================
def set_servo(ch, angle):
    """Drive one servo to a logical angle, applying invert + trim + clamp."""
    if invert[ch]:
        angle = 180 - angle
    angle += trim[ch]
    angle = max(0, min(180, angle))
    if estop_active():             # emergency stop latched - refuse
        return
    kit.servo[ch].angle = angle


def build_pose(hip, upp, low):
    """All four legs share one logical pose."""
    out = [0] * N
    out[FL_HIP], out[FL_UPP], out[FL_LOW] = hip, upp, low
    out[FR_HIP], out[FR_UPP], out[FR_LOW] = hip, upp, low
    out[BL_HIP], out[BL_UPP], out[BL_LOW] = hip, upp, low
    out[BR_HIP], out[BR_UPP], out[BR_LOW] = hip, upp, low
    return out


def move_to_pose(target, duration_s, steps):
    """Smoothly interpolate from the current pose to a target pose."""
    start = list(current_angle)
    for s in range(1, steps + 1):
        t = s / steps
        for i in range(N):
            set_servo(i, int(start[i] + (target[i] - start[i]) * t))
        time.sleep(duration_s / steps)
    for i in range(N):
        current_angle[i] = target[i]


def center_all():
    """Move every servo to 90 (the assumed start pose)."""
    for i in range(N):
        set_servo(i, 90)
        current_angle[i] = 90

# ============================================================
#  SETUP
# ============================================================
def setup():
    global kit

    i2c = busio.I2C(board.SCL, board.SDA)

    # i2cdetect-style scan
    while not i2c.try_lock():
        pass
    found = i2c.scan()
    i2c.unlock()
    print("I2C devices found:", [hex(a) for a in found])

    if PCA_ADDR not in found:
        raise SystemExit(
            "!! PCA9685 (0x40) NOT found on the bus.\n"
            "   Check SDA/SCL wiring, 3.3V to VCC, shared ground, and that I2C is enabled."
        )
    print("PCA9685 detected.")

    kit = ServoKit(channels=16, i2c=i2c, address=PCA_ADDR)
    for ch in range(N):
        kit.servo[ch].set_pulse_width_range(SERVO_MIN_US, SERVO_MAX_US)
        kit.servo[ch].actuation_range = 180

# ============================================================
#  MAIN
# ============================================================
if __name__ == "__main__":
    # optional command-line duration
    duration = DEFAULT_DURATION_S
    if len(sys.argv) > 1:
        try:
            duration = float(sys.argv[1])
        except ValueError:
            print(f"Ignoring bad duration '{sys.argv[1]}', using {duration}s")

    setup()

    # start from a known centered pose, then rise slowly
    print("Centering...")
    center_all()
    time.sleep(0.5)

    print(f"Standing up slowly over {duration}s...")
    move_to_pose(build_pose(STAND_HIP, STAND_UPP, STAND_LOW),
                 duration_s=duration, steps=STEPS)
    print("-> standing")