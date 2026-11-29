"""Hold one channel at its calibrated centre so a slipped belt can be refitted.

Only that channel is driven. The PCA9685 repeats its last pulse, so the other
eleven stay limp and the leg can be positioned by hand. The hold is BOUNDED and
relaxes in a finally: a servo left energised cooks, and two have already been
lost that way.
"""
import signal, sys, time
sys.path.insert(0, "/home/senpai/robodog")
import main as dog
import gait

CH = int(sys.argv[1]) if len(sys.argv) > 1 else 2
SEC = float(sys.argv[2]) if len(sys.argv) > 2 else 240.0

dog.setup(center=False)
gait.reload_cfg()
ctr = gait.NEUTRAL[CH]
phys = gait.STAND[gait.ROLE[CH % 3]] + gait.sign_of(CH) * (ctr - gait.NEUTRAL[CH])

# make SIGTERM run the finally, so a killed script still relaxes the servo
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))

print(f"holding ch{CH} at its calibrated centre {ctr:.0f} "
      f"(physical {phys:+.0f} deg - the knee's mechanical stop)")
print(f"the other 11 channels stay LIMP. bounded hold: {SEC:.0f}s\n")
try:
    dog.set_servo(CH, ctr)
    t0 = time.time()
    while time.time() - t0 < SEC:
        left = SEC - (time.time() - t0)
        print(f"\r  holding... {left:5.0f}s left   (ctrl-C to release early)",
              end="", flush=True)
        time.sleep(1.0)
    print()
except KeyboardInterrupt:
    print("\n  released early")
finally:
    dog.relax()
    print("-> all servos relaxed (PWM off)")
