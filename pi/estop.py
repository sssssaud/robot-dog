#!/usr/bin/env python3
"""Emergency stop you control, independent of the web UI.

    python estop.py            latch the stop - nothing can move
    python estop.py --clear    release it
    python estop.py --status   show the current state

Two layers, on purpose:

  1. the flag file. main.set_servo() refuses every write while it exists, in
     every process - web UI, gait thread, console. This is what makes the stop
     stick: cutting PWM alone is useless, because a running gait re-powers the
     channel on its very next frame.
  2. cutting PWM directly, to drop whatever is already energised.

The flag is the important half, and it is just a file - so if python itself is
broken, this still works from any shell:

    touch /tmp/robodog_estop      # stop
    rm /tmp/robodog_estop         # release

Releasing does not move anything. The legs stay limp until you command a pose.
"""
import os
import sys
import time

FLAG = "/tmp/robodog_estop"
ADDR = 0x40              # PCA9685. Hardcoded rather than imported from main.py:
                         # the stop must still work when main.py is what is broken.
N_CHANNELS = 16          # cut the whole board, not just the 12 we drive


def active():
    """True while the stop is latched. The one definition - main.py,
    calibrate.py and stand.py all import this rather than re-testing the path,
    so there is no way for one of them to drift and keep driving servos."""
    return os.path.exists(FLAG)


def cut_pwm(tries=10, gap=0.05):
    """Latch every channel's full-OFF bit, then READ BACK to prove it took.

    Returns None only when the read-back confirms every channel is off, and
    otherwise a string naming what is still driven. The old version returned
    None whenever no exception was raised, which is not the same thing: it
    reported success while all twelve channels were still pulsing, and a servo
    stalled and overheated on the strength of that report.

    Writes the chip's own full-OFF bit (OFF_H bit 4) over raw smbus2 instead of
    going through the adafruit driver - fewer layers between this and the pins,
    and it holds the output low regardless of what the driver does.
    """
    try:
        from smbus2 import SMBus
    except Exception as exc:
        return f"driver unavailable ({exc.__class__.__name__})"
    try:
        with SMBus(1) as bus:
            for _ in range(tries):          # repeat to beat writes in flight
                for ch in range(N_CHANNELS):
                    bus.write_byte_data(ADDR, 0x08 + 4 * ch, 0x00)   # OFF_L
                    bus.write_byte_data(ADDR, 0x09 + 4 * ch, 0x10)   # OFF_H full-OFF
                time.sleep(gap)
            still = [ch for ch in range(N_CHANNELS)
                     if not bus.read_byte_data(ADDR, 0x09 + 4 * ch) & 0x10]
        return None if not still else f"channels still driven: {still}"
    except Exception as exc:
        return f"bus error ({exc})"


def main(argv):
    if "--status" in argv:
        print("STOPPED - latched" if os.path.exists(FLAG) else "running - not latched")
        return 0

    if "--clear" in argv:
        try:
            os.remove(FLAG)
        except FileNotFoundError:
            pass
        print("released. Nothing moved - command a pose when you are ready.")
        return 0

    # latch FIRST: from this instant every set_servo() in every process refuses.
    with open(FLAG, "w") as fh:
        fh.write(f"{time.time():.0f}\n")
    print("STOPPED - all servo writes blocked")

    err = cut_pwm()
    if err:
        print(f"   (PWM not cut: {err} - servos still blocked by the flag,")
        print("    but they hold their last position. Kill power if a leg is loaded.)")
    else:
        print("   PWM cut on all 16 channels - legs are limp, support the dog")
    print("\nrelease with:  python estop.py --clear")
    return 0


def _selfcheck():
    """Flag round-trip, without touching any hardware."""
    import main as dog          # noqa: F401  (needs the Pi's adafruit stack)
    main(["--clear"])
    assert not dog.estop_active(), "clear left the flag set"
    main([])
    assert dog.estop_active(), "latch did not set the flag"
    assert dog.set_servo(0, 90) is None and dog.estop_active(), "write not refused"
    main(["--clear"])
    assert not dog.estop_active(), "could not release"
    print("selfcheck OK - latch blocks writes, clear releases")


if __name__ == "__main__":
    # Re-exec under the project venv, where the PCA9685 driver lives. Without this,
    # "python3 estop.py" still latches the flag (that part is pure stdlib) but cannot
    # cut PWM - a stop that half works is worse than one that fails loudly.
    _venv = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".venv", "bin", "python")
    if os.path.exists(_venv) and os.path.realpath(sys.executable) != os.path.realpath(_venv):
        os.execv(_venv, [_venv] + sys.argv)

    sys.exit(_selfcheck() if "--selfcheck" in sys.argv else main(sys.argv[1:]))
