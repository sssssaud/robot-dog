# PAVLOV MINI — ENGINEERING HANDOVER

**Last updated:** 2026-11-20  
**Robot:** Pavlov Mini, 12-servo quadruped  
**Repository:** https://github.com/sssssaud/robot-dog (private)  
**Built by:** Shaikh Saud, MGM University IICT

---

## 0. READ THIS FIRST

This is the honest record. There is a separate polished document
(`pavlov-mini.pdf`) that describes only what the machine does; **this file is
the opposite** — it is every problem that was hit, what each one actually
turned out to be, and what is still unsolved. If you have just been handed this
robot, read this file before you touch anything.

**Where the project stands.** The robot stands up on its own, walks a crawl
gait, measures its own attitude and can level itself. It does **not** yet walk
unsupported for long without a hand nearby, and there is a documented geometric
reason for that (Section 6.1). The electronics and power are sound. Two legs
currently need a belt refitted (Section 6.3).

**The single most useful lesson from this project:** almost every "software"
or "sensor" problem turned out to be **mechanical or electrical**. Four separate
times, days were spent theorising about control maths, sensor fusion and signs,
and the actual cause was a loose wire, an undersized power supply, a slipped
belt, or a wrong number in a model. **Before you debug code, prove the hardware.**

---

## 1. WHAT IT IS

| | |
|---|---|
| Compute | Raspberry Pi 4 Model B **Rev 1.5**, Debian 13, Python via `uv` |
| Servo driver | PCA9685, I²C `0x40`, 12 of 16 channels used |
| IMU | **BNO055**, I²C `0x28` (note: `main.py` prints "BNO080" — wrong label, harmless) |
| Servos | 12 × MG995, ~1 N·m, ~300 °/s |
| Legs | FL, FR, BL, BR; three joints each: HIP (lateral), UPP (thigh), LOW (knee) |
| Link lengths | femur 100 mm, tibia 100 mm |
| Hip positions | ±91.7 mm fore-aft, ±53.55 mm lateral |
| Power (servos) | Bench PSU, **6.0 V**, current knob at MAXIMUM |
| Power (Pi) | Its own USB-C supply — see Section 5.1, this mattered enormously |
| Network | Wi-Fi `<home-wifi-ssid>`; Tailscale `<tailscale-ip>`, hostname `robodawg` |
| SSH | `ssh senpai@<tailscale-ip>` |

### Servo channel map and calibration

Measured on the assembled robot 2026-10-19. These are the servo's own 0–180
values, **not** joint degrees.

| CH | Name | min | max | **ctr** | Note |
|---:|---|---:|---:|---:|---|
| 0 | FL_HIP | 118 | 133 | **133** | ctr sits ON max — no travel one way |
| 1 | FL_UPP | 0 | 180 | 40 | |
| 2 | FL_LOW | 4 | 150 | **150** | ctr on max (knee on its stop) |
| 3 | FR_HIP | 71 | 101 | 88 | |
| 4 | FR_UPP | 0 | 180 | 125 | |
| 5 | FR_LOW | 0 | 108 | **108** | ctr on max |
| 6 | BL_HIP | 0 | 29 | **28** | 29 is a mechanical limit — body blocks beyond |
| 7 | BL_UPP | 0 | 180 | 134 | |
| 8 | BL_LOW | 2 | 83 | **83** | ctr on max |
| 9 | BR_HIP | 72 | 102 | 87 | |
| 10 | BR_UPP | 0 | 180 | 134 | |
| 11 | BR_LOW | 0 | 114 | **114** | ctr on max |

At every centre the knee rests on its mechanical stop, so the centred pose is
repeatable **and is the tallest pose the robot has** (≈193 mm). Going from
centres to the 170 mm stance is therefore a *descent*, not a climb.

---

## 2. SAFETY — READ BEFORE POWERING ANYTHING

1. **The bench PSU switch is the only real emergency stop.** A software stop is
   not a stop. If something goes wrong, kill the PSU first, ask questions after.
2. **Servos stay energised after a script exits.** The PCA9685 keeps repeating
   its last pulse. Every routine must end in `relax()` (and in a `finally`
   block). **Two servos have already been cooked by forgetting this.**
3. **Never run `main.setup()` with `center=True` unattended** — it snaps all
   twelve servos to centre at full speed.
4. **The gears have already stripped once.** They are nylon. A joint driven
   into a mechanical stop will strip. This is why every commanded angle is
   clamped against the measured limits.
5. **Do not recharge the dead 3S pack.** It is dead and should be disposed of.
6. **Never power the Pi from the bench PSU's 5 V GPIO pins.** That bypasses the
   polyfuse and the input protection. Give the Pi its own supply.

---

## 3. HOW TO RUN IT

```bash
ssh senpai@<tailscale-ip>
cd ~/robodog

# always check these two first
vcgencmd get_throttled        # MUST read 0x0
python3 -c "import smbus2"     # or: uv run python i2c_scan.py

# nothing moves — just checks
uv run python gait.py --dry           # replays every gait pose, checks limits
uv run python test_balance_math.py    # balance maths, fake IMU, no hardware
uv run python test_read_roll_pitch.py # IMU read filter, fake IMU

# these MOVE the robot — hand on the PSU switch
uv run python gait.py --center 10     # all joints to calibrated centres
uv run python gait.py --stand 15      # four-stage rise, hold, relax
uv run python gait.py --traj 4        # walk 4 cycles
uv run python balance.py --run 20     # hold the body level for 20 s
```

**Always start from the centres.** Every sequence in this project begins there
so the first movement is from a known pose.

---

## 4. WHAT WORKS

Stands up from folded in four stages. Walks a crawl gait. Reads its own
attitude to a 0.007° noise floor. Levels itself by per-leg foot height, and
*holds* the correction. Runs the same kinematics in a PyBullet simulation as on
the hardware. Full detail is in `pavlov-mini.pdf` next to this file.

---

## 5. PROBLEMS THAT WERE SOLVED — AND WHAT THEY ACTUALLY WERE

Read these. Each one cost days, and each one looked like something it wasn't.

### 5.1 The Pi browned out constantly — it was a phone charger on a long cable

**Symptom.** `vcgencmd get_throttled` read `0x50005` (under-voltage live,
throttled live). I²C died mid-walk with `OSError: [Errno 5]`. The PCA9685
vanished from the bus entirely — answering 1 of 5 scans — and came back at
power-on defaults, meaning its logic rail had actually dropped out.

**What it looked like.** Servo current spiking and dragging the Pi's rail down.
That was the theory for weeks, and it was wrong.

**What it actually was.** Measured 2026-10-25 with the board **completely bare**
— no LiDAR, no camera, nothing on USB, load average 0.07, CPU at its 600 MHz
idle floor — it *still* tripped, 4 times in 30 one-second samples. So the
servos were never required to cause it.

The Pi ran off a **phone charger on an over-long USB cable**. Thin USB cable is
~0.2 Ω/m per conductor, so a 2 m lead is ~0.8 Ω round trip; at the Pi 4's
0.6–1 A idle draw that is 0.5–0.8 V of drop, landing 4.3–4.6 V at the board
against a **4.63 V trip point**. The long thin lead alone accounted for the
whole symptom. The charger compounded it — most give 5 V at 2–2.4 A where a
Pi 4 wants 3 A, and sag on a load step.

**Fix.** A shorter, thicker USB-C cable. After the swap: `0x0` on all 30
samples, no sticky bits, zero under-voltage messages in 4.5 hours.

**Lesson.** The rail was never adequate. The servos only ever made an
already-marginal supply worse.

### 5.2 The right side wouldn't move — the PSU current limit was set low

**Symptom.** For weeks, with all twelve servos driven, the right-hand legs
would not move. Each moved fine on its own.

**What it looked like.** A wiring fault, a dead channel, a code bug.

**How it was settled.** `probe_center.py` reads the PCA9685's **raw ON/OFF
registers** while holding a pose. All twelve channels were emitting 1011–2344 µs
and stable over 5 s. That proved the *signal* side healthy and left only power.

**What it actually was.** The bench PSU's current limit. Turning the I-adj knob
to maximum let real current flow for the first time — and the robot walked on
the ground that day.

**Lesson.** Raw registers prove the signal reaches the driver. They do **not**
prove the wire reaches the servo, and they say nothing about current.

### 5.3 The IMU looked broken — it was one loose wire on ch2

**Symptom.** IMU balance calibration gave different answers every run. Board
rotation measured 131° then 114°. Identical poses differed by 10°. Three stands
gave means of −2.75 / +2.39 / −0.59 with one **179.20° spread**.

**What it looked like.** Sensor noise, a bad mounting, a quaternion sign bug.
Signs were flipped twice chasing it.

**What it actually was.** **`ch2` (FL_LOW) had a loose wire.** The front-left
knee simply wasn't driving. Every whole-body measurement taken during that
period was worthless.

**Lesson, and it is the big one.** *Before trusting any whole-body measurement,
confirm all twelve channels actually drive.* A solid stand shows 0.03–0.13° of
spread within one hold; **degrees of run-to-run drift means something mechanical.**
After the wire was fixed, run-to-run spread was 0.18° roll / 1.07° pitch.

### 5.4 The "quaternion sign fix" was dead code — the real bug was bus corruption

**Symptom.** Residual 1–2.5° errors in roll/pitch.

**What it looked like.** `read_roll_pitch()` carried an `if qr < 0: negate all
four` block, commented as the fix for the 179° spread.

**What it actually was.** That block is a **mathematical no-op**.
`quat_to_roll_pitch` builds roll and pitch only from products of two components
and from squares, so it is already invariant under q → −q. Proven by arithmetic:
output bit-identical with and without it. It never fixed anything.

The real fault: about **1% of I²C reads come back corrupted** — a single bit
flips in the quaternion's w byte (`qr = −1.00006`, i.e. `0xBFFF` where `0x3FFF`
belongs) while x/y/z keep their true signs. That is *not* the antipode, so it
**mirrors** the attitude: a true roll −0.615 / pitch +1.224 reads as
+0.616 / −1.224. On 3 of 299 samples that is 1.2° roll and 2.5° pitch error,
which clears `balance.py`'s 1.5° deadband.

**Fix.** `read_roll_pitch()` now takes a **median of three reads**. Measured on
hardware, same bus, same moment: roll spread 1.1333 → 0.0000 mm, pitch
2.5391 → 0.0070, outliers 1/300 → 0. The raw accel and gyro were always healthy
(66 and 71 distinct values per 100 samples) — it was the bus, and the
under-voltage of 5.1 was the prime suspect.

### 5.5 Balance oscillated forever — it needed integral action

**Symptom.** The levelling loop never settled.

**What it actually was.** Two separate things, and one hid the other.

*The hidden structural fault.* `correction()` returned `base + dz` — an
**absolute target**. The attitude is a direct function of the four foot heights,
so holding the body level against a standing lean requires the heights to
**hold** an offset. An absolute target around a fixed `base` cannot: the moment
the tilt was nulled the target fell back to `base`, the offset was undone, and
the lean returned. Against a 3.4 / −2.1° lean it oscillated between 1.8° and
3.7° forever.

*Why hardware could never have found it.* Two sign errors cancelled.
`tilt_heights`' docstring claimed "raising a FOOT lowers that corner" — but `h`
is depth **below** the hip, so a bigger `h` *extends* the leg and lifts that
corner (+14 mm = +14.65° of roll, measured). `do_calib_axes` had negated its
commanded angles because of that docstring, and `correction()` separately added
"how high the body sits" to `h` instead of subtracting it. The loop moved the
right way **for the wrong reason**, so nothing on the robot would have looked wrong.

**Fix.** Signs made honest; `correction()` returns an increment that `do_run`
accumulates. Measured: absolute ends at 1.815° still oscillating (last-8 spread
1.874); incremental settles at **1.109°**, inside the deadband, last-8 spread
**0.000**. Verified on hardware: a forced 13.55° roll recovered to 1.20° in
~2.2 s and **held** the offset at 171/169/171/169.

`test_balance_math.py` pins all of this with a fake IMU and no hardware.

### 5.6 The simulation was a different robot

**Symptom.** The sim's behaviour bore no relation to the real machine.

**What it actually was.** Three separate faults.

1. `sim/robot.py` assumed **"servo 90 is neutral"** and carried its own `STAND`
   fitted by `find_stance.py`. The real centres are 133/40/150/88/125/108/28/
   134/83/87/134/114 — nowhere near 90 — and gait's centre knee is −30° (its
   mechanical stop) against find_stance's −97.4°. A policy or gait trained on
   that mapping commands angles that mean something else on the hardware.
   **Fix:** the sim now imports `pi/gait.py` and inverts gait's own
   `to_logical`, so it cannot drift from the robot.

2. The URDF's **thigh lower limit was 0.0 rad**, 20.9° tighter than the real
   servos (FL_UPP reaches −25° physical, FR_UPP −40°). The sim clamped the back
   half of every stance stroke and the "planted" foot lifted 58 mm off the floor.
   **Fix:** widened to −45°; `calibration.json` still supplies the real per-channel range.

3. The URDF's **fore-aft runs opposite to the real mounting**. Commanding
   `ik(+u)` put the foot at exactly `−u` for every u, with the height exact.
   **Every check in the module passed while this was wrong**, because stance has
   u = 0 and −0 == 0. **Fix:** the sim reflects the thigh about the vertical,
   a no-op at stance and exact elsewhere, and a regression check now measures
   whether a planted foot lands on its target (18.3 mm, vs ~190 mm when mirrored).

After these: mapping round-trip 0 failures, stance foot within **2 mm** of its
hip, stance height **169.3 mm** against 170 commanded.

### 5.7 The configured stride never fitted the leg

`strideMm` was 200. The knee's −30° stop caps reach at **193.2 mm**, so half a
200 mm stride at h 170 needs 100 mm of the 91.8 mm available. 2 of 26 gait
samples were being clamped, which is why the *measured* foot sweep was 149 mm
and not 200. Set to **140**: nothing clamps and the sweep is a symmetric 104 mm
on all four legs.

---

## 6. WHAT IS STILL OPEN

### 6.1 The support margin is exactly zero — this is the fundamental one

With the feet under the hips and the mass at the body centre, the distance from
the centre of mass to the edge of the support triangle is **exactly 0.00 mm for
all four swing legs.** The robot is on a knife edge the instant any foot leaves
the ground. This is pure geometry: for a rectangular footprint every support
triangle's limiting edge is a diagonal of that rectangle, and every diagonal
passes through its centre. **Mass, friction and servo torque change nothing.**

This is *why* it needs a hand. The hand is the missing feedback controller.

Three gait-level cures were derived and **all three measured to fail**:

| Attempt | Result |
|---|---|
| Fore-aft body shift (`comShiftMm`, implemented, ships at 0) | cannot help — the required direction flips **discontinuously** at each handover: at phase .245 the front FL is still airborne and wants the body back, at .250 the rear BR is airborne and wants it forward. No smooth periodic shift serves both. |
| Constant diagonal stance skew | all four margins reduce to two diagonal sums, and lifting FL and lifting BR want **opposite signs of the same sum**. Both directions measured −12.33 mm at 20 mm. |
| Raising `duty` to open a four-footed window | worse: −10.08 mm at 0.80, −25.02 mm at 0.90, because a longer stance leaves the planted feet at more extreme positions when one lifts. |

**What this means for you.** Do not try to fix this with gait parameters — it
has been done and measured. The answer is the IMU balance loop (`balance.py`),
which corrects by **foot height** and needs no hip travel. That loop is written,
fixed and verified on hardware. Combining it with the walk is the open work.

Measured, open loop vs balance closed, over 6 walking cycles:

| | open loop | balance closed |
|---|---|---|
| roll mean | −12.85° | **−4.63°** |
| pitch mean | +3.63° | **−0.52°** |
| worst tilt | 37.81° | **26.89°** |

Balance cut the lean 2.8×, but the per-leg corrections **saturated at the ±15 mm
cap** (`dFR −15`, `dBL +15` pinned), so the controller ran out of authority.
Raising that cap is the obvious next experiment. **Caveat:** part of that lean
was probably the belt slipping (6.3) — the lean grew monotonically across cycles
(20.44 → 34.67), which is what a progressively slipping belt looks like, not
what a control problem looks like. **Re-measure after the belts are fixed.**

### 6.2 Two hips have no travel, so the body cannot lean

`ch0` (FL_HIP) ctr 133 sits **on** its max 133; `ch6` (BL_HIP) ctr 28 sits one
below its max 29. Both can only move one direction. Consequently `roll` in
`gait.json` is pinned at **0.0** — the body no longer leans to shift weight,
which is the classic cure for 6.1. A horn re-seat on those two channels would
restore it. **The owner explicitly declined to do this** (the horns have been
re-seated many times already), so the work was directed at solutions that need
no hip travel. Respect that unless he says otherwise.

### 6.3 Two legs need their belts refitted — DO THIS FIRST

`ch8`'s leg (**BL**, back-left) and the leg in front of it (**FL**, front-left)
had their drive belts come off. A slipped belt physically changes the relation
between servo angle and joint angle, so those channels' calibration numbers are
no longer valid. **No software change can fix this.**

Measured evidence, standing:

| | morning (calibration good) | after |
|---|---|---|
| roll | +0.52° | +0.46° — unchanged |
| pitch | +2.34° | **+12.00°** — +9.7° shifted |

A +12° pitch over the 183.4 mm wheelbase means the rear sits **~39 mm low**,
which matches the back-left knee not carrying load. Spread was 0.00° in both
axes, so the robot was *resting*, not balancing.

**Procedure.** Hold the channel at its calibrated centre, fit the belt with the
joint at the matching position, tighten, release:

```bash
cd ~/robodog
uv run python hold_ch.py 2 240        # FL knee at ctr 150 (knee on its stop)
uv run python hold_ch.py 8 240        # BL knee at ctr 83
uv run python hold_ch.py 0,1,2 180    # whole FL leg at centres, to inspect
```
`hold_ch.py` drives only the listed channels, leaves the rest limp so the leg
can be positioned by hand, bounds the hold in time and relaxes in a `finally`.
If the belt goes on at exactly the centre position, the existing calibration
stays valid and no recalibration is needed.

### 6.4 The robot has never been weighed

The URDF's masses are **guessed**: 3.494 kg total with four links at 0.000 kg
and a 2.000 kg body. That body figure is almost certainly too high — the
envelope is 260×160×90 mm = 3744 cm³, so 2.0 kg of PLA would be ~40% solid,
far denser than a normal 15–25% infill print.

An estimate of **2.394 kg** is in `sim/masses.json`, marked `_measured: false`,
with the parts list behind every number. It is **deliberately not applied to
the URDF**, because a mass sweep found a knife edge:

| total mass | result in sim |
|---|---|
| 2.24 kg | walks forward, 1.2° tilt |
| 2.30 kg | falls over |

**A 60 g difference flips the outcome.** This number must be weighed, not
estimated. Put the robot (and one leg separately) on a kitchen scale, edit
`sim/masses.json`, set `_measured: true`, run `python sim/set_masses.py`.

### 6.5 The simulation's dynamics are not yet trustworthy

Its *kinematics* are verified (5.6). Its *dynamics* are not, and cannot be until
6.4 is done. Known facts: at a light mass the sim "walks" 1.4 m in 6 cycles, but
that is **skating, not stepping** — it survives friction 0.2 (real stepping
needs grip), advances 235 mm per cycle against a 149 mm foot sweep, and the
planted foot slips 1.2 mm per sample. Do not trust that result.

The feet were 11 mm collision **cubes** with spherical visuals; a cube contacts
on a corner as soon as the leg rotates. They are now 5.5 mm spheres. Honest
result: **this did not improve stability** — it is kept on physical merit, not
because it helped.

### 6.6 Not currently fitted

- **LiDAR** (YDLIDAR X2) — driver works (`pi/lidar.py`, binary 0xAA55 frames on
  `/dev/ttyUSB0` @ 115200). When last mounted it spun at 2.6 Hz against ~7 Hz
  spec and saw nothing beyond 1.6 m on an 8 m unit — check 5 V and the adapter's
  `M_CTR` pin. **Verified absent 2026-10-25:** no `/dev/ttyUSB*`.
- **Camera** — `No cameras available`.
- **Battery** — none. A **6 V / 10 A BEC** is required. The LM2596 bucks cannot
  come back (3 A datasheet, ~2 A real, against 5–8 A moving and 20 A+ stalled).
  **A 3S pack straight into 6 V servos would destroy them.**
- **OLED** (`0x3C`/`0x3D`) never answers, even with the bus 6/6 solid and the Pi
  un-throttled. It is a separate wiring fault — do not blame the rail.

### 6.7 Smaller open items

- `home.py --selfcheck` fails: `ch2: home target 100 outside its lock limits 0-62`.
- Wi-Fi country code is unset.
- The Pi's clock runs on UTC (5:30 behind IST) — its log timestamps will not
  match your watch.
- `tools/add-wifi.sh` in the repo takes the password as a **command-line
  argument**, so it lands in shell history. A prompting version using
  `read -r -s` is better.

---

## 7. TRAPS THAT COST REAL TIME

These are specific, non-obvious, and each one wasted a session.

1. **`calib.py` silently clamps `ctr` into min/max.** If you set a centre
   outside the stored limits it is **discarded without a word**. Always set the
   limits FIRST, then the centre.

2. **A PCA9685 channel that is off reads `65792`, not `0`.** "Idle" has three
   faces. Testing `== 0` invents a 1762° position out of nothing. Decode the
   FULL_OFF bit (`off & 0x1000`) — and note `duty_cycle` lies, because it only
   decodes the OFF register.

3. **Servos stay energised after a script exits.** Covered in Section 2, worth
   repeating: the PCA9685 holds the last pulse. `relax()` in a `finally`.

4. **A loose wire fakes sensor noise.** Section 5.3. If repeatability is drifting
   by degrees between runs, stop analysing and go check that all twelve channels
   actually drive.

5. **Compensating errors are worse than single errors.** Section 5.5 — two sign
   mistakes cancelled, so the system behaved *almost* correctly and no hardware
   test could reveal it. When something works for a reason you cannot explain,
   that is a bug you have not found yet.

6. **A check that passes can be passing for the wrong reason.** Section 5.6 —
   every self-check in the sim module passed while the fore-aft was mirrored,
   because stance has u = 0 and −0 == 0. Test at a value where the error would
   show.

7. **Test control maths against a fake sensor before spending a hardware
   session.** `test_balance_math.py` and `test_read_roll_pitch.py` both stub the
   hardware, run on a laptop, and each one found a real bug.

---

## 8. WHERE THINGS LIVE

```
pi/                    control stack — runs on the Pi at ~/robodog
  main.py              bus setup, servo state, logical angle -> pulse
  gait.py              foot-space gait, IK, four-stage rise, --dry self-check
  balance.py           levels the body by per-leg foot height
  calib.py             shared calibration storage
  calibration.json     the measured per-servo table (Section 1)
  gait.json            stance height, stride, lift, cycle rate, duty
  imu_zero.json        IMU offset + the measured sensor-to-body matrix
  test_*.py            hardware-free self-checks
  hold_ch.py           hold chosen channels at centre (belt refitting)
  probe_center.py      raw PCA9685 pulse registers — proves the signal side
  estop.py             independent emergency-stop web UI
  loadtest.py          proves the supply before a demo
sim/                   PyBullet model
  robot.py             drives the URDF with the ROBOT'S OWN kinematics
  masses.json          link masses — ESTIMATES, _measured: false
  set_masses.py        pushes masses into the URDF, inertia included
  urdf/pavlov_mg995.urdf   the model actually used
docs/
  pavlov-mini.pdf      the polished 15-page technical document
  HANDOVER.md          this file
STATUS.md              the long-form running log, dated
```

Backups on the Pi are named `*.bak.pre-<change>` — e.g.
`main.py.bak.pre-medianfilter`, `balance.py.bak.pre-incremental`. The git
history is detailed; commit messages explain *why*, not just what.

---

## 9. IF YOU ARE PICKING THIS UP TOMORROW

In this order:

1. **Check power.** `vcgencmd get_throttled` must read `0x0`. If not, suspect
   the Pi's USB-C cable and supply before anything else (5.1).
2. **Refit the two belts** (6.3). Everything measured while they are off is
   worthless — see 5.3 for why that matters.
3. **Confirm all twelve channels drive.** `wiggle.py`, `livecheck.py`,
   `probe_center.py`. Do not skip this.
4. **Re-run the balance calibration** on a flat hard floor:
   `balance.py --zero`, then `balance.py --calib-axes`, then
   `balance.py --run 20`. The axes step tilts the robot by a known amount and
   solves the sensor mapping itself — read its check line, it tells you whether
   the surface was good enough.
5. **Weigh the robot** (6.4). Five minutes, and it unblocks the whole simulation.
6. **Then** attack unsupported walking: raise the balance correction cap above
   ±15 mm and re-measure the open-loop vs closed-loop table in 6.1.

Do **not** start by rewriting the gait. The gait has been measured extensively
and the maths in 6.1 is settled.

---

*Written as a handover so the next person does not repeat the four weeks that
produced it. Everything above is measured or taken from the repository; where
something is an estimate it says so.*
