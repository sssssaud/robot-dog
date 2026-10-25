"""Drive the centres and read the PCA9685's RAW pulse registers while holding.

The log cannot tell a real move from a no-op: move_to_pose() writes and returns.
And duty_cycle lies - the adafruit getter only decodes the OFF register, so a
channel with ON == OFF (pulse width ZERO) still reports a healthy-looking number.
Only the raw ON/OFF pair says whether a servo is being told anything.
"""
import time
import main as dog
import gait

LED0_ON_L = 0x06


def raw(ch):
    buf = bytearray(4)
    dev = dog.kit._pca.i2c_device
    with dev:
        dev.write_then_readinto(bytes([LED0_ON_L + 4 * ch]), buf)
    on = buf[0] | (buf[1] << 8)
    off = buf[2] | (buf[3] << 8)
    return on, off


def dump(tag):
    print(f"\n  {tag}")
    print("   ch  ON     OFF    width  us     verdict")
    for ch in range(12):
        on, off = raw(ch)
        if off & 0x1000:
            print(f"   {ch:2d}  {on:5d}  {off:5d}  {'-':>5}  {'-':>6}  FULL_OFF (no pulse)")
            continue
        w = (off - on) & 0x0FFF
        us = w / 4096.0 * 20000.0
        ok = "ok" if 400 < us < 2700 else "OUT OF SERVO RANGE"
        if w == 0:
            ok = "ZERO WIDTH - servo told nothing"
        print(f"   {ch:2d}  {on:5d}  {off:5d}  {w:5d}  {us:6.0f}  {ok}")


dog.setup(center=False)
dump("BEFORE the move (idle/relaxed state)")

print("\n-> driving centres", [int(v) for v in gait.NEUTRAL])
dog.move_to_pose(list(gait.NEUTRAL), duration_s=1.5, steps=45)
dump("WHILE HOLDING the centres")

time.sleep(5)
dump("after 5 s of hold")

dog.relax()
print("\nrelaxed - legs limp")
