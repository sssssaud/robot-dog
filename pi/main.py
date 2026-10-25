#!/usr/bin/env python3
"""
RoboDog control  -  Raspberry Pi + PCA9685 (servos) + BNO080 (IMU)

Run with:
    uv run python main.py

Then type commands:
    stand    -> rise into the standing pose
    sit      -> sit (front legs 80, back legs 140)
    forward  -> move-forward pose
    stay     -> hold the current pose
    center   -> all servos to 90 (use when installing horns)
    test     -> sweep every servo to its limits, then center
    balance  -> IMU self-balance until Ctrl+C   (needs USE_IMU = True)
    quit     -> exit
"""

import os
import signal
import sys
import time
import math
from statistics import median

# ---- hardware libraries (installed via: uv add adafruit-circuitpython-servokit ...) ----
try:
    import board
    import busio
    from adafruit_servokit import ServoKit
except ImportError:
    raise SystemExit(
        "Hardware libraries not found.\n"
        "Run:  uv add adafruit-circuitpython-servokit adafruit-circuitpython-bno08x"
    )

# ============================================================
#  CONFIG  -  tune these
# ============================================================
USE_IMU = True          # set True only after the dog stands reliably

N = 12                   # number of servos
SERVO_MIN_US = 500       # pulse width (microseconds) for 0 degrees
SERVO_MAX_US = 2500      # pulse width for 180 degrees  (matches the Arduino tuning)

# Channel map (same as your table)
FL_HIP, FL_UPP, FL_LOW = 0, 1, 2
FR_HIP, FR_UPP, FR_LOW = 3, 4, 5
BL_HIP, BL_UPP, BL_LOW = 6, 7, 8
BR_HIP, BR_UPP, BR_LOW = 9, 10, 11

# Calibration - the single source of truth is calibration.json, written by
# calibrate.py and by the twin's "save calibration" button. It used to be
# hardcoded here and the file was ignored, so tuning it changed nothing.
import calib

_CAL = calib.load_calibration()
trim   = [s["trim"] for s in _CAL["servos"]]      # fine offset per channel, degrees
invert = [s["invert"] for s in _CAL["servos"]]    # FR/BR are mirrored
LIMIT  = [[s["min"], s["max"]] for s in _CAL["servos"]]   # lock limits, LOGICAL space
CENTER = [s["center"] for s in _CAL["servos"]]    # the standing pose, LOGICAL space


def reload_calibration():
    """Re-read calibration.json into trim/invert/LIMIT. Moves nothing."""
    global _CAL
    _CAL = calib.load_calibration()
    for i, s in enumerate(_CAL["servos"]):
        trim[i], invert[i] = s["trim"], s["invert"]
        LIMIT[i] = [s["min"], s["max"]]
        CENTER[i] = s["center"]
    print("-> calibration reloaded: trim=" + " ".join(f"{t:g}" for t in trim))
    return _CAL

# Standing pose (logical: hip / upper / lower). Raise STAND_UPP toward 105 if it sags.
STAND_HIP, STAND_UPP, STAND_LOW = 90, 90, 90

# Motor-test sweep range. Start NARROW (e.g. 30..150) and widen once nothing binds;
# a stalled MG995 draws a lot of current and gets hot fast.
TEST_MIN, TEST_MAX = 0, 180

# I2C addresses
PCA_ADDR = 0x40
IMU_ADDR = 0x28

# ============================================================
#  STATE
# ============================================================
kit = None
bno = None
imu_ready = False
display = None                # dual-OLED face (display.DisplayManager), set in setup()
current_pose = "idle"         # name of the last pose/command, shown on the OLED
current_angle = [90] * N      # remembers where each servo is, for smooth motion


def display_state():
    """Snapshot used by the OLED face."""
    rp = read_roll_pitch()
    return {
        "pose":  current_pose,
        "imu":   imu_ready,
        "roll":  rp[0] if rp else 0.0,
        "pitch": rp[1] if rp else 0.0,
        "avg":   sum(current_angle) // N,
    }


# ============================================================
#  LOW-LEVEL HELPERS
# ============================================================
# Emergency stop. estop.py - run from your own terminal - creates this file.
# The check lives in set_servo because EVERY servo write in every process routes
# through here: the web UI, a gait thread, the console. Guarding one caller would
# leave the others still able to drive the legs.
from estop import FLAG as ESTOP_FLAG, active as estop_active


def set_servo(ch, angle):
    """Drive one servo to a logical angle: lock limits, then invert + trim.

    Same order as calibrate.py:apply_servo - the tool that writes
    calibration.json - so what you tune there is what you get here.

    Refuses to move at all while the emergency stop is latched.
    """
    if estop_active():
        return
    lo, hi = LIMIT[ch]
    angle = lo if angle < lo else hi if angle > hi else angle   # LOGICAL space
    if invert[ch]:
        angle = 180 - angle
    angle += trim[ch]
    angle = max(0, min(180, angle))
    kit.servo[ch].angle = angle


def build_pose(hip, upp, low):
    """All four legs share one logical pose."""
    out = [0] * N
    out[FL_HIP], out[FL_UPP], out[FL_LOW] = hip, upp, low
    out[FR_HIP], out[FR_UPP], out[FR_LOW] = hip, upp, low
    out[BL_HIP], out[BL_UPP], out[BL_LOW] = hip, upp, low
    out[BR_HIP], out[BR_UPP], out[BR_LOW] = hip, upp, low
    return out


def move_to_pose(target, duration_s=2.0, steps=60):
    """Smoothly interpolate from the current pose to a target pose."""
    start = list(current_angle)
    for s in range(1, steps + 1):
        t = s / steps
        for i in range(N):
            set_servo(i, int(start[i] + (target[i] - start[i]) * t))
        time.sleep(duration_s / steps)
    for i in range(N):
        current_angle[i] = target[i]


# ============================================================
#  POSES / COMMANDS
# ============================================================
def stand_up():
    move_to_pose(build_pose(STAND_HIP, STAND_UPP, STAND_LOW), duration_s=2.0)
    print("-> standing")


def sit_down():
    t = build_pose(STAND_HIP, 80, STAND_LOW)   # front uppers -> 80
    t[BL_UPP] = 140                            # back uppers -> 140
    t[BR_UPP] = 140
    move_to_pose(t, duration_s=1.5)
    print("-> sitting")


def forward_pose():
    move_to_pose(build_pose(110, 90, 90), duration_s=1.5)
    print("-> forward pose")


def stay():
    for i in range(N):
        set_servo(i, current_angle[i])
    print("-> staying (holding current pose)")


def center_all():
    for i in range(N):
        set_servo(i, 90)
        current_angle[i] = 90
    print("-> all servos centered (90)")


def park_pose():
    """The resting pose: `center` from calibration.json, one value per joint.

    calibrate.py's `set CTR` button writes those values, so retuning the park
    pose is a job for the UI - not an edit in here.
    """
    return [s["center"] for s in _CAL["servos"]]


def park():
    """Fold the dog down into its resting pose, body on the ground.

    Sync first: move_to_pose interpolates from current_angle, which is [90]*12
    until something says otherwise, and lurching from a pose the dog was never
    in is how this build has lost servos before.
    """
    if kit is None:
        print("no servo board - not parking")
        return
    sync_from_hardware()
    move_to_pose(park_pose(), duration_s=2.5)
    set_pose("park")
    print("-> parked (body down). Safe to cut power.")


def _park_on_sigterm(signum, frame):
    """Graceful shutdown (systemd stop, `kill`) - fold down before PWM dies.

    SIGINT is deliberately NOT hooked. Ctrl+C is the panic key, and parking is
    2.5 s of motion - the opposite of stopping.
    ponytail: only covers a graceful stop. Yank the power and no code runs,
    which is why the pose is low and resting rather than standing.
    """
    print("\n-> SIGTERM: parking before exit")
    try:
        park()
    except Exception as e:
        print("park failed, exiting anyway:", e)
    sys.exit(0)


def read_hardware_angles():
    """Ask the PCA9685 where each channel is actually parked.

    Returns a 12-list of logical angles, or None per channel that is not holding
    a real servo pulse:
      * 0          - relax() zeroed it, or it was never driven
      * >= 0xFFFF  - the PCA9685's FULL_ON/FULL_OFF bit is set. FULL_OFF (which
                     reads back as 65792) is its POWER-ON DEFAULT, so this is
                     what every channel looks like after the PSU is cycled.
    A servo pulse is only ever 5-12% duty, so anything outside that window is
    not a position. Trusting it put 1762 deg into current_angle and the next
    move_to_pose() slammed every leg into its lower limit on the way "back".
    """
    pca = kit._pca
    out = []
    for ch in range(N):
        try:
            duty = pca.channels[ch].duty_cycle
        except Exception:
            out.append(None)
            continue
        if not 0 < duty < 0xFFFF:
            out.append(None)
            continue
        us = duty / 65535.0 * (1_000_000.0 / pca.frequency)
        a = (us - SERVO_MIN_US) * 180.0 / (SERVO_MAX_US - SERVO_MIN_US)
        if invert[ch]:
            a = 180.0 - a
        out.append(round(a - trim[ch], 1))
    return out


def sync_from_hardware():
    """Load the real servo positions into current_angle.

    Without this, current_angle is just the [90]*12 it was initialised to, so
    anything that interpolates from "where we are" would lurch from a pose the
    dog was never in.
    """
    got = read_hardware_angles()
    live = 0
    for ch, a in enumerate(got):
        if a is not None:
            current_angle[ch] = a
            live += 1
        else:
            # Idle channel: relaxed, or never driven since power-up. Either way the
            # leg is limp near its calibrated standing pose, NOT at 90 - several of
            # these centers are 70deg away from it. Seeding 90 here is what makes
            # the first move_to_pose() slam the dog across that gap.
            current_angle[ch] = CENTER[ch]
    print(f"-> synced {live}/{N} channels from the PCA9685: "
          + " ".join("--" if a is None else f"{a:.0f}" for a in got))
    if live < N:
        print(f"   {N - live} idle channel(s) assumed at their calibrated center: "
              + " ".join(f"{CENTER[ch]:g}" for ch, a in enumerate(got) if a is None))
    return got


def relax():
    """Cut PWM on every channel so the servos go limp and stop fighting you.

    The legs will drop, so only use this with the dog supported or already down.
    Any later set_servo() call powers that channel back up.
    """
    for i in range(N):
        kit._pca.channels[i].duty_cycle = 0
    print("-> all servos relaxed (PWM off) - legs are limp")


def test_all():
    """Sweep each servo to both limits one at a time, then re-center."""
    print("== MOTOR TEST: each servo to its limits, then reset ==")
    for ch in range(N):
        print(f"   testing CH{ch}")
        for a in range(90, TEST_MAX + 1, 3):
            set_servo(ch, a); time.sleep(0.015)
        for a in range(TEST_MAX, TEST_MIN - 1, -3):
            set_servo(ch, a); time.sleep(0.015)
        for a in range(TEST_MIN, 91, 3):
            set_servo(ch, a); time.sleep(0.015)
        current_angle[ch] = 90
        time.sleep(0.3)
    print("== test done, all centered ==")


# ============================================================
#  IMU BALANCE (optional)
# ============================================================
def quat_to_roll_pitch(qi, qj, qk, qr):
    """Convert the IMU quaternion (x, y, z, w order) to roll/pitch in degrees."""
    sinr_cosp = 2.0 * (qr * qi + qj * qk)
    cosr_cosp = 1.0 - 2.0 * (qi * qi + qj * qj)
    roll = math.atan2(sinr_cosp, cosr_cosp)

    sinp = max(-1.0, min(1.0, 2.0 * (qr * qj - qk * qi)))
    pitch = math.asin(sinp)
    return math.degrees(roll), math.degrees(pitch)


def read_roll_pitch():
    """Return (roll, pitch) in degrees, or None if the IMU isn't ready.

    Median of three reads. About 1% of I2C reads come back with a bit flipped in
    the quaternion's w byte (qr = -1.00006, 0xBFFF where 0x3FFF belongs) while
    x/y/z keep their true signs. That is not the antipode, so it MIRRORS roll and
    pitch: a true roll -0.615 / pitch +1.224 reads as +0.616 / -1.224. At 1-2.5 deg
    that clears balance.py's deadband and would command a spurious correction.
    A median drops any single bad sample; the raw accel/gyro are clean, so this is
    the bus, not the sensor - suspect the Pi's under-voltage.

    No sign-pinning here on purpose: quat_to_roll_pitch builds roll and pitch only
    from products of two components and from squares, so it is already invariant
    under q -> -q. The old `if qr < 0: negate` block was a proven no-op.
    """
    if not imu_ready:
        return None
    rp = []
    for _ in range(3):
        q = bno.quaternion
        if q is None or None in q:
            continue
        qr, qi, qj, qk = q             # BNO055 reports (w, x, y, z)
        rp.append(quat_to_roll_pitch(qi, qj, qk, qr))
    if not rp:
        return None
    # ponytail: median of 2 averages them, so one bad read halves the error
    # instead of vanishing. Reads have never actually dropped (0 misses in 600+).
    return median(r for r, _ in rp), median(p for _, p in rp)


GAIN = 1.2
DEADBAND = 2.0

def balance(roll, pitch):
    if abs(roll) < DEADBAND:
        roll = 0
    if abs(pitch) < DEADBAND:
        pitch = 0
    r = int(roll * GAIN)
    p = int(pitch * GAIN)

    set_servo(FL_HIP, STAND_HIP - r);  set_servo(BL_HIP, STAND_HIP - r)   # left
    set_servo(FR_HIP, STAND_HIP + r);  set_servo(BR_HIP, STAND_HIP + r)   # right
    set_servo(FL_UPP, STAND_UPP - p);  set_servo(FR_UPP, STAND_UPP - p)   # front
    set_servo(BL_UPP, STAND_UPP + p);  set_servo(BR_UPP, STAND_UPP + p)   # back


def balance_loop():
    if not imu_ready:
        print("IMU not available (set USE_IMU = True and check wiring).")
        return
    print("Balancing... press Ctrl+C to stop.")
    try:
        while True:
            rp = read_roll_pitch()
            if rp is None:                  # not calibrated yet
                time.sleep(0.05)
                continue
            balance(*rp)
            time.sleep(0.02)
    except KeyboardInterrupt:
        print("\n-> stopped balancing")


# ============================================================
#  SETUP  -  scan the bus, then bring up the hardware
# ============================================================
def setup(center=True):
    """Bring up I2C, servos, IMU and the OLED face.

    center=False skips the startup centering. Pass it whenever the dog is
    already standing on the floor in a pose you care about - center_all()
    drives all 12 servos to 90 and will scramble it.
    """
    global kit, bno, imu_ready, display

    i2c = busio.I2C(board.SCL, board.SDA)

    # --- i2cdetect-style scan ---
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

    # --- servo driver ---
    kit = ServoKit(channels=16, i2c=i2c, address=PCA_ADDR)
    for ch in range(N):
        kit.servo[ch].set_pulse_width_range(SERVO_MIN_US, SERVO_MAX_US)
        kit.servo[ch].actuation_range = 180

    # --- IMU (optional) ---
    if USE_IMU and IMU_ADDR in found:
        try:
            import adafruit_bno055
            bno = adafruit_bno055.BNO055_I2C(i2c, address=IMU_ADDR)
            # bno.enable_feature(adafruit_bno08x.BNO_REPORT_ROTATION_VECTOR)
            imu_ready = True
            print("IMU (BNO080) ready.")
        except Exception as e:
            print("IMU init failed, continuing without balance:", e)
    elif USE_IMU:
        print("IMU (0x4B) not on the bus - balance disabled.")

    # --- dual OLED face (optional) ---
    from display import DisplayManager
    display = DisplayManager(state_fn=display_state, i2c=i2c)
    display.start()
    if display.ok:
        print("OLED face ready (0x3C).")

    # start from a known, centered pose - unless the caller asked us not to move
    if center:
        center_all()
    else:
        print("-> startup centering skipped (nothing moved)")
        sync_from_hardware()   # so current_angle reflects reality, not [90]*12

    signal.signal(signal.SIGTERM, _park_on_sigterm)   # fold down on a clean stop


# ============================================================
#  COMMAND LOOP
# ============================================================
def set_pose(name):
    """Record the current pose name and make the OLED eyes happy for a moment."""
    global current_pose
    current_pose = name
    if display:
        display.cheer()


def _gait(direction=+1, turn=False, steps=3):
    """Static crawl walk. See gait.py; tune via gait.json."""
    import sys
    import gait
    gait.walk(sys.modules[__name__], steps, direction, turn)


def walk_forward(): _gait(+1)
def walk_back():    _gait(-1)
def turn_left():    _gait(+1, turn=True)
def turn_right():   _gait(-1, turn=True)


COMMANDS = {
    "walk": walk_forward,
    "back": walk_back,
    "turnl": turn_left,
    "turnr": turn_right,
    "stand": stand_up,
    "sit": sit_down,
    "forward": forward_pose,
    "stay": stay,
    "center": center_all,
    "park": park,
    "relax": relax,
    "sync": sync_from_hardware,
    "test": test_all,
    "balance": balance_loop,
}

def command_loop():
    print("\nReady. Commands:", " / ".join(COMMANDS.keys()), "/ quit")
    while True:
        try:
            cmd = input("robodog> ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if cmd in ("quit", "exit", "q"):
            break
        if cmd == "":
            continue
        action = COMMANDS.get(cmd)
        if action:
            set_pose(cmd)
            action()
        else:
            print(f"? unknown: '{cmd}'  (try: {', '.join(COMMANDS.keys())})")
    print("bye")


def _selfcheck():
    """The park pose must sit inside every joint's own lock limits.

    set_servo() silently clamps to LIMIT, so a center outside [min, max] parks
    the dog somewhere other than the pose that was captured - and says nothing.
    """
    pose = park_pose()
    assert len(pose) == N, f"expected {N} angles, got {len(pose)}"
    bad = [f"ch{i} {pose[i]} not in {LIMIT[i][0]}-{LIMIT[i][1]}"
           for i in range(N) if not LIMIT[i][0] <= pose[i] <= LIMIT[i][1]]
    assert not bad, "park pose outside lock limits: " + "; ".join(bad)
    print("selfcheck OK - park pose inside all 12 fences:")
    print("   " + " ".join(f"{a:g}" for a in pose))


if __name__ == "__main__":
    if "--selfcheck" in sys.argv:
        _selfcheck()
    else:
        setup()
        command_loop()