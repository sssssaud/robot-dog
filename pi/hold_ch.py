"""Hold given channels at their calibrated centres. Others stay limp.

The PCA9685 repeats its last pulse, so only the listed channels are driven and
the rest can be moved by hand. The hold is BOUNDED and relaxes in a finally -
a servo left energised cooks, and two have already been lost that way.

usage: hold_ch.py 6,7,8 [seconds]
"""
import signal, sys, time
sys.path.insert(0, "/home/senpai/robodog")
import main as dog
import gait

CHS = [int(c) for c in sys.argv[1].split(",")] if len(sys.argv) > 1 else [2]
SEC = float(sys.argv[2]) if len(sys.argv) > 2 else 180.0

dog.setup(center=False)
gait.reload_cfg()
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))

print("channel   name       ctr   physical")
for ch in CHS:
    role = gait.ROLE[ch % 3]
    print(f"   {ch:2d}     {gait.NAMES[ch] if hasattr(gait, 'NAMES') else role:9s} "
          f"{gait.NEUTRAL[ch]:5.0f}   {gait.STAND[role]:+5.0f} deg")
others = [c for c in range(12) if c not in CHS]
print(f"\nlimp (movable by hand): {others}")
print(f"bounded hold {SEC:.0f}s\n")

try:
    for ch in CHS:
        dog.set_servo(ch, gait.NEUTRAL[ch])
    t0 = time.time()
    while True:
        left = SEC - (time.time() - t0)
        if left <= 0:
            break
        print(f"  holding, {left:.0f}s left")
        time.sleep(min(30.0, left))
except KeyboardInterrupt:
    print("  released early")
finally:
    dog.relax()
