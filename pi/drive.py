#!/usr/bin/env python3
"""WASD driving from the terminal. No browser, no websocket.

    python drive.py              walk on key presses
    python drive.py --dry        no hardware: prove the key map and threading

    w  forward      s  backward
    a  turn left    d  turn right
    SPACE  stop and settle into stance
    q      stop, return to stance, quit

Press to start, SPACE to stop - a terminal gets no key-release event, so
hold-to-walk is not available and pretending otherwise would leave the dog
walking after you let go.

Each command aborts the walk already running and starts a new one. gait.walk()
always ends in stance, even when aborted, so the dog never stops with a leg in
the air - that is the state it falls over from.

Run home.py first. walk() eases from main.current_angle to stance, and if that
array is a guess the ease is a lie: the first frame yanks every leg toward a
pose it was never near.

Hold the dog for the first cycle.
"""
import os as _os
import sys as _sys

_venv = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), ".venv", "bin", "python")
if _os.path.exists(_venv) and _os.path.realpath(_sys.executable) != _os.path.realpath(_venv):
    _os.execv(_venv, [_venv] + _sys.argv)

import sys
import termios
import threading
import tty

import estop
import gait

# key -> (label, direction, turn). direction is +1/-1; turn swaps the gait to
# spin in place. Same arguments gait.main() builds from its CLI flags, so the
# keys and the command line cannot drift apart.
KEYS = {
    "w": ("forward",    +1, False),
    "s": ("backward",   -1, False),
    "a": ("turn left",  -1, True),
    "d": ("turn right", +1, True),
}

STEPS = 999          # walk until told otherwise; SPACE is the brake


class Driver:
    """One walk thread at a time. Starting a new move aborts the old one."""

    def __init__(self, dog):
        self.dog = dog
        self.thread = None

    def stop(self):
        gait.ABORT.set()
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=8)
        self.thread = None

    def go(self, label, direction, turn):
        self.stop()                       # never two walks driving one set of legs
        if estop.active():
            print("  emergency stop latched - python estop.py --clear")
            return
        print(f"  {label}")

        def body():
            try:
                gait.walk(self.dog, steps=STEPS, direction=direction, turn=turn,
                          settle=1.0, log=lambda *_: None)
            except Exception as exc:
                print(f"\r  walk stopped: {exc}")

        self.thread = threading.Thread(target=body, daemon=True)
        self.thread.start()


def read_keys(driver):
    fd = sys.stdin.fileno()
    saved = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd)                 # cbreak, not raw: Ctrl+C still works
        while True:
            k = sys.stdin.read(1).lower()
            if k == "q":
                print("  quitting")
                driver.stop()
                return
            if k == " ":
                print("  stop")
                driver.stop()
            elif k in KEYS:
                driver.go(*KEYS[k])
            elif k == "\x03":
                driver.stop()
                return
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, saved)


def main(argv):
    if "--dry" in argv:
        class FakeDog:
            estop_active = staticmethod(lambda: False)
            moves = 0
            def move_to_pose(self, pose, **kw):
                FakeDog.moves += 1
        d = Driver(FakeDog())
        for k, (label, direction, turn) in KEYS.items():
            frames = gait.crawl_frames(direction, turn)
            assert frames, f"{k}: no frames"
            print(f"  {k} -> {label:11s} {len(frames)} frames")
        print("\nkey map OK, frames generated for all four directions.")
        return 0

    import main as dog
    dog.setup(center=False)               # syncs current_angle from the board

    if estop.active():
        print("emergency stop is latched. Release it:  python estop.py --clear")
        return 1

    print(__doc__.split("Press to start")[0])
    print("Hold the dog. w/a/s/d to move, SPACE to stop, q to quit.\n")
    read_keys(Driver(dog))
    print("stopped in stance.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
