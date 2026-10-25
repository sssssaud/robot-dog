"""Is the IMU actually usable for balancing? Sample it and report noise + drift."""
import sys
import time

import main as dog

STAND = "--stand" in sys.argv

dog.setup(center=False)
if not dog.imu_ready:
    raise SystemExit("IMU not ready - nothing to balance with")

if STAND:
    import gait
    gait.reload_cfg()
    print("standing first - a limp dog flopped on a slope reads nothing useful")
    gait.ease_in(dog)
    time.sleep(1.5)

print("calib status (sys, gyro, accel, mag), 0-3 each:", dog.bno.calibration_status)
print("\n  t     roll     pitch    (deg)")
rolls, pitches, misses = [], [], 0
t0 = time.time()
for i in range(60):
    rp = dog.read_roll_pitch()
    if rp is None:
        misses += 1
    else:
        rolls.append(rp[0])
        pitches.append(rp[1])
        if i % 6 == 0:
            print(f"  {time.time()-t0:4.1f}  {rp[0]:+7.2f}  {rp[1]:+7.2f}")
    time.sleep(0.05)

print(f"\nsamples {len(rolls)}/60, misses {misses}")
if rolls:
    print(f"roll  mean {sum(rolls)/len(rolls):+7.2f}  spread {max(rolls)-min(rolls):5.2f} deg")
    print(f"pitch mean {sum(pitches)/len(pitches):+7.2f}  spread {max(pitches)-min(pitches):5.2f} deg")
    print("\nspread is the noise floor - the deadband has to sit above it.")

if STAND:
    dog.relax()
    print("relaxed - legs limp")
