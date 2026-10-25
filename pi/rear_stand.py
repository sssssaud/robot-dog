"""Stand the two REAR legs only; the front pair stays parked on its centres.

Two things this answers at once:
  - half the servos move (6, not 12), so if the rear pair stands cleanly the
    earlier failure was supply capacity, not torque.
  - BR's foot was reported not reaching the ground while BL's did. With only
    the rear pair driven there is nothing else to look at.

Front legs are left at their centres rather than relaxed: there every knee
rests on its mechanical stop, so the structure holds them up and they draw
almost nothing. Relaxing them would just drop the nose.
"""
import argparse
import time

import main as dog
import gait

REAR = (6, 7, 8, 9, 10, 11)        # BL hip/upp/low, BR hip/upp/low


def ramp(targets, duration_s=1.5, steps=45):
    """Interpolate only the channels in `targets` ({ch: angle}); leave the rest
    alone. The PCA9685 repeats its last pulse, so untouched channels hold."""
    start = {ch: dog.current_angle[ch] for ch in targets}
    for s in range(1, steps + 1):
        t = s / steps
        for ch, end in targets.items():
            dog.set_servo(ch, int(start[ch] + (end - start[ch]) * t))
        time.sleep(duration_s / steps)
    for ch, end in targets.items():
        dog.current_angle[ch] = end


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--height", type=float, default=170.0,
                    help="rear stand height in mm (centres sit at 193)")
    ap.add_argument("--hold", type=float, default=12.0)
    ap.add_argument("--scan", action="store_true",
                    help="step the rear pair 190 -> 145 mm, holding each")
    ap.add_argument("--lo", type=float, default=145.0)
    ap.add_argument("--step", type=float, default=9.0)
    a = ap.parse_args()

    dog.setup(center=False)
    gait.reload_cfg()

    print("1/2 all twelve -> centres")
    dog.move_to_pose(list(gait.NEUTRAL), duration_s=1.5, steps=45)
    time.sleep(0.8)

    heights = [a.height]
    if a.scan:
        heights, h = [], 190.0
        while h >= a.lo - 1e-9:
            heights.append(h)
            h -= a.step

    print(f"2/2 rear pair only, front stays on centres (193 mm)")
    try:
        for h in heights:
            gait.G["standHeight"] = h
            targets = {ch: gait.ik_stance()[ch] for ch in REAR}
            thigh, knee = gait.ik(0.0, h)
            drop = 193.0 - h
            print(f"  rear h {h:5.0f} mm   thigh {thigh:+5.1f}  knee {knee:+6.1f}  "
                  f"back end {drop:4.0f} mm below the front")
            ramp(targets, duration_s=0.9, steps=27)
            time.sleep(a.hold if not a.scan else 3.0)
    except KeyboardInterrupt:
        print("interrupted")
    finally:
        dog.relax()
        print("relaxed - legs limp")


if __name__ == "__main__":
    main()
