#!/usr/bin/env python3
"""
console.py - interactive RoboDog console. YOU drive it, nothing moves on its own.

Differences from main.py that matter:
  * does NOT centre the servos on startup (that is what scrambled the legs)
  * reads the PCA9685 registers to learn where the servos actually are
  * Ctrl+C aborts the current motion and drops back to the prompt
  * `relax` cuts the PWM so the servos stop holding and you can pose by hand
  * `step` advances the walk ONE frame at a time

    ./.venv/bin/python console.py
"""
import sys
import time

import gait
import main as dog

# never move anything during setup
dog.center_all = lambda: print("(startup centering skipped - nothing moved)")
SPEED = 1.0          # seconds per move; change with `speed`


def us_to_angle(us):
    lo, hi = dog.SERVO_MIN_US, dog.SERVO_MAX_US
    return (us - lo) * 180.0 / (hi - lo)


def readback():
    """Ask the PCA9685 where each channel is actually parked."""
    pca = dog.kit._pca
    out = []
    for ch in range(12):
        try:
            duty = pca.channels[ch].duty_cycle
        except Exception:
            out.append(None); continue
        if duty == 0:
            out.append(None)                      # channel idle / never driven
            continue
        us = duty / 65535.0 * (1_000_000.0 / pca.frequency)
        a = us_to_angle(us)
        if dog.invert[ch]:
            a = 180.0 - a
        out.append(round(a - dog.trim[ch], 1))
    return out


def sync():
    """Trust the hardware, not the assumption that everything is at 90."""
    got = readback()
    known = [a for a in got if a is not None]
    for ch, a in enumerate(got):
        if a is not None:
            dog.current_angle[ch] = int(round(a))
    print("readback:", " ".join("--" if a is None else f"{a:.0f}" for a in got))
    if len(known) < 12:
        print(f"  {12 - len(known)} channel(s) idle (no PWM yet) - assumed 90")
    return got


def move(target, secs=None, steps=None):
    """Interruptible interpolation. Ctrl+C stops where it is."""
    secs = SPEED if secs is None else secs
    steps = max(4, int(secs * 30)) if steps is None else steps
    start = list(dog.current_angle)
    try:
        for s in range(1, steps + 1):
            t = s / steps
            t = t * t * (3.0 - 2.0 * t)                 # ease in/out
            for i in range(12):
                v = int(start[i] + (target[i] - start[i]) * t)
                dog.set_servo(i, v)
                dog.current_angle[i] = v
            time.sleep(secs / steps)
    except KeyboardInterrupt:
        print("\n  ^C - stopped mid-move, holding here")
        return False
    return True


def relax():
    """Cut PWM: servos stop holding torque so you can pose the legs by hand."""
    for ch in range(12):
        dog.kit._pca.channels[ch].duty_cycle = 0
    print("PWM off on all 12 channels - legs are limp. `sync` after you reposition.")


def show(pose=None):
    pose = dog.current_angle if pose is None else pose
    for L, nm in gait.NAME.items():
        h, u, lo = gait.LEG_CH[L]
        print(f"  {nm}  hip(ch{h:2d})={pose[h]:4.0f}   upp(ch{u:2d})={pose[u]:4.0f}   low(ch{lo:2d})={pose[lo]:4.0f}")


HELP = """
commands
  pos                  show where each joint is (and re-read the hardware)
  sync                 re-read PCA9685 registers into the software's idea of "now"
  relax                cut PWM - servos go limp, pose the legs by hand
  ch <n> <angle>       drive one channel, e.g.  ch 4 100
  leg <FL|FR|BL|BR> <hip> <upp> <low>
  stance               ease into the walking stance
  frames [f|b|l|r]     list the walk cycle's frames without moving
  step                 advance the walk by ONE frame  (Enter repeats it)
  walk [n]             n full cycles (default 1)
  back / left / right  one cycle in that direction
  speed <secs>         seconds per move (now: {speed})
  q                    quit (leaves servos where they are)

Ctrl+C aborts whatever is moving and returns here. It never exits.
"""


def main():
    global SPEED
    dog.setup(center=False)   # never slam the legs to 90 just because a console opened
    print("\nnothing has moved. reading the hardware:")
    sync()
    print(HELP.format(speed=SPEED))

    frames = gait.crawl_frames(+1)
    idx = 0
    last = ""

    while True:
        try:
            raw = input("dog> ").strip()
        except (EOFError, KeyboardInterrupt):
            print(); break
        if raw == "" and last:
            raw = last                      # bare Enter repeats (handy for `step`)
        if not raw:
            continue
        last = raw
        p = raw.split()
        c = p[0].lower()

        try:
            if c in ("q", "quit", "exit"):
                break
            elif c == "help":
                print(HELP.format(speed=SPEED))
            elif c == "pos":
                sync(); show()
            elif c == "sync":
                sync()
            elif c == "relax":
                relax()
            elif c == "speed":
                SPEED = float(p[1]); print(f"speed = {SPEED}s per move")
            elif c == "ch":
                ch, a = int(p[1]), int(p[2])
                t = list(dog.current_angle); t[ch] = a
                print(f"ch{ch} -> {a}"); move(t, secs=SPEED)
            elif c == "leg":
                L = [k for k, v in gait.NAME.items() if v == p[1].upper()][0]
                t = list(dog.current_angle)
                gait.set_leg(t, L, float(p[2]) - 90, float(p[3]) - 90, float(p[4]) - 90)
                print(f"{p[1].upper()} -> {p[2]},{p[3]},{p[4]}"); move(t, secs=SPEED)
            elif c == "stance":
                print("easing to stance"); move(gait.stance(), secs=max(SPEED, 2.0))
            elif c in ("frames",):
                d = {"b": (-1, False), "l": (+1, True), "r": (-1, True)}.get(
                    (p[1][0].lower() if len(p) > 1 else "f"), (+1, False))
                frames = gait.crawl_frames(*d); idx = 0
                for i, (tag, ps) in enumerate(frames):
                    up = [gait.NAME[l] for l in gait.feet_up(ps)]
                    print(f"  {i:2d} {tag:12s} up={up}")
                print(f"({len(frames)} frames loaded, `step` starts at 0)")
            elif c == "step":
                tag, ps = frames[idx % len(frames)]
                up = [gait.NAME[l] for l in gait.feet_up(ps)]
                print(f"frame {idx % len(frames):2d}/{len(frames)-1}  {tag}  up={up}")
                if move(ps, secs=SPEED):
                    idx += 1
            elif c in ("walk", "back", "left", "right"):
                n = int(p[1]) if len(p) > 1 and p[1].isdigit() else 1
                d = {"walk": (+1, False), "back": (-1, False),
                     "left": (+1, True), "right": (-1, True)}[c]
                fr = gait.crawl_frames(*d)
                print(f"{c} x{n}  (Ctrl+C to stop)")
                ok = move(gait.stance(), secs=max(SPEED, 2.0))
                for k in range(n):
                    if not ok: break
                    print(f"  cycle {k+1}/{n}")
                    for tag, ps in fr:
                        print(f"    {tag}")
                        ok = move(ps, secs=gait.G["tPhase"])
                        if not ok: break
                if ok:
                    move(gait.stance(), secs=1.5)
            else:
                print(f"? {c!r} - type `help`")
        except KeyboardInterrupt:
            print("\n  ^C")
        except (IndexError, ValueError) as e:
            print(f"  bad arguments: {e}")

    print("bye - servos left exactly where they are")


if __name__ == "__main__":
    main()
