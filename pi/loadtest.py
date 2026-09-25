"""Prove the servo supply can hold all twelve legs BEFORE the demo does.

Homing one servo at a time passes on a supply that cannot hold a pose: the peak
is a single motor, and the real failure arrives a minute later when all twelve
are drawing hold current together. That is exactly how today went - every
channel homed fine, then the bus died while the legs just stood there.

So this drives the full home pose and then sits on it, watching the bus. The
bus is the only current meter we have: a PCA9685 whose PRE_SCALE has gone back
to 0x1E lost power, which is a brownout, not a wiring fault.

  python loadtest.py             # 60 second hold
  python loadtest.py --hold 120  # longer, for a supply you are unsure about
  python loadtest.py --selfcheck # no hardware needed
"""
import os as _os
import sys as _sys

_venv = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), ".venv", "bin", "python")
if _os.path.exists(_venv) and _os.path.realpath(_sys.executable) != _os.path.realpath(_venv):
    _os.execv(_venv, [_venv] + _sys.argv)

import time

PRESCALE_REG = 0xFE
PRESCALE_50HZ = 0x79      # what setup() leaves behind
PRESCALE_RESET = 0x1E     # power-on default: seeing this means the chip rebooted

DEAD, RESET, OK = "dead", "reset", "ok"


def classify(sample):
    """One PRE_SCALE read -> what it means. None is a failed read."""
    if sample is None:
        return DEAD
    if sample == PRESCALE_RESET:
        return RESET
    return OK


def verdict(samples, hold):
    """(passed, one-line summary) from the hold-phase samples.

    Pure, so the go/no-go rule is testable without a robot attached."""
    if not samples:
        return False, "no samples taken - the test never got to the hold phase"
    states = [classify(s) for s in samples]
    dead = states.count(DEAD)
    reset = states.count(RESET)
    if reset:
        return False, (f"FAIL - the chip lost power {reset}x in {hold}s. "
                       "The supply cannot hold twelve servos.")
    if dead:
        return False, (f"FAIL - bus unreadable on {dead}/{len(states)} checks. "
                       "Marginal supply or a connection that opens under load.")
    return True, f"PASS - {len(states)} checks over {hold}s, no dropout, no reset."


def _read_prescale():
    from smbus2 import SMBus
    for _ in range(3):
        try:
            with SMBus(1) as bus:
                return bus.read_byte_data(0x40, PRESCALE_REG)
        except Exception:
            time.sleep(0.15)
    return None


def run(hold, skip=()):
    import estop, home
    import main as dog

    if estop.active():
        print("emergency stop is latched. Release it:  python estop.py --clear")
        return 1

    dog.setup(center=False)
    steps = [(ch, a) for ch, a in home.plan() if ch not in skip]
    if skip:
        print(f"     skipping channels {sorted(skip)} - leaving them unpowered")

    print(f"1/2  driving the home pose, {len(steps)} channels, one at a time")
    for ch, target in steps:
        try:
            dog.set_servo(ch, target)
            dog.current_angle[ch] = target
        except Exception as exc:
            print(f"     ch{ch} -> {target}: WRITE FAILED ({type(exc).__name__})")
            print("     the supply is already failing. Stopping before anything cooks.")
            _relax(dog)
            return 1
        time.sleep(0.35)
    print("     all twelve commanded, legs are holding.")

    print(f"2/2  holding for {hold}s - this is the part that has been failing")
    samples, t0, last = [], time.time(), None
    while time.time() - t0 < hold:
        sample = _read_prescale()
        samples.append(sample)
        state = classify(sample)
        if state != last:                       # only speak when something changes
            print(f"     {time.time() - t0:5.1f}s  {state}")
            last = state
        time.sleep(0.5)

    passed, summary = verdict(samples, hold)
    _relax(dog)
    print()
    print(summary)
    return 0 if passed else 1


def _relax(dog):
    for _ in range(10):
        try:
            dog.relax()
            print("PWM cut, legs limp.")
            return
        except Exception:
            time.sleep(0.3)
    print("could not cut PWM - the bus is gone. Pull the supply by hand.")


def selfcheck():
    assert classify(None) == DEAD
    assert classify(PRESCALE_RESET) == RESET
    assert classify(PRESCALE_50HZ) == OK

    ok, msg = verdict([PRESCALE_50HZ] * 120, 60)
    assert ok and msg.startswith("PASS"), msg

    ok, _ = verdict([PRESCALE_50HZ] * 50 + [PRESCALE_RESET], 60)
    assert not ok, "one reset must fail the whole test"

    ok, _ = verdict([PRESCALE_50HZ] * 50 + [None], 60)
    assert not ok, "one unreadable check must fail the whole test"

    ok, _ = verdict([], 60)
    assert not ok, "no samples is a failure, not a pass"

    import home
    steps = home.plan()
    assert sorted(ch for ch, _ in steps) == list(range(12)), steps
    print("selfcheck OK - verdict is strict, plan covers all 12 channels once")
    return 0


def main(argv):
    if "--selfcheck" in argv:
        return selfcheck()
    hold = 60
    if "--hold" in argv:
        hold = int(argv[argv.index("--hold") + 1])
    skip = set()
    if "--skip" in argv:
        skip = {int(x) for x in argv[argv.index("--skip") + 1].split(",")}
    return run(hold, skip)


if __name__ == "__main__":
    _sys.exit(main(_sys.argv[1:]))
