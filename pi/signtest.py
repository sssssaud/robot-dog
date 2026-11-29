"""One thigh at a time, 40 degrees, so the swing direction is unmistakable.

Each channel sweeps whichever way it has room for; SWEEP records the sign so
the observed physical direction can be mapped back to logical +.
"""
import json, time, main

ORDER = [(1, "FL front-left"), (4, "FR front-right"),
         (7, "BL back-left"), (10, "BR back-right")]
STAND_PITCH = -7.0
AMOUNT = 40.0

main.setup(center=False)
cal = {s["ch"]: s for s in json.load(open("calibration.json"))["servos"]}

stance = {ch: cal[ch]["center"] + STAND_PITCH for ch, _ in ORDER}
for ch, st in stance.items():
    main.set_servo(ch, st)
time.sleep(1.5)

for ch, nm in ORDER:
    st = stance[ch]
    room_up = cal[ch]["max"] - st
    room_dn = st - cal[ch]["min"]
    sign = +1 if room_up >= room_dn else -1
    amt = min(AMOUNT, room_up if sign > 0 else room_dn)
    print(f"\n### ch{ch} {nm}: {st:.0f} -> {st + sign * amt:.0f} "
          f"(logical {'+' if sign > 0 else '-'}{amt:.0f})", flush=True)
    for rep in (1, 2):
        for i in range(1, 21):
            main.set_servo(ch, st + sign * amt * i / 20)
            time.sleep(0.05)
        print(f"    rep{rep} HOLD", flush=True)
        time.sleep(3.0)
        for i in range(19, -1, -1):
            main.set_servo(ch, st + sign * amt * i / 20)
            time.sleep(0.05)
        time.sleep(1.0)
    print(f"    {nm} done, next leg in 2.5s", flush=True)
    time.sleep(2.5)
print("\ndone - sab stance pe wapas")
