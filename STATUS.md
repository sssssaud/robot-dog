# Pavlov Mini — status & roadmap
Updated 2026-09-18 (the old "demo 15 Sept" countdown here was stale — confirm the new date)

## Control stack (confirmed on hardware)
Pi 4 → PCA9685 @0x40 (12 servos) + BNO055 @0x28. **Not** the Arduino Mega.
Run everything with `~/robodog/.venv/bin/python` (uv is not on the SSH PATH).

Channels, from `calibration.json`:

| ch | 0 1 2 | 3 4 5 | 6 7 8 | 9 10 11 |
|---|---|---|---|---|
| leg | FL | FR | BL | BR |
| role | HIP(roll) UPP(pitch) LOW(knee) | same | same | same |
| invert | false | **true** | false | **true** |

## Done
- **2026-09-22 — gait self-check passes for the first time (FAILURES: 0), on both laptop and Pi.**

  **Root cause of "the gait cannot move":** in `calibration.json`, **11 of 12 channels had `center` sitting
  exactly ON a limit** (ch0 130 in 0..130, ch1 128 in 0..128, ch9 90 in 0..90, …). Only **ch3** had room on
  both sides — 82 in 0..150 — and ch3 is the one channel Saud physically re-measured. So the original sweep
  only ever captured **one direction** per joint; the other limit was never measured and got written as the
  standing value itself. The gait's ± offsets then clamped to zero on one side.

  `center` is the **STANDING** pose, not a park pose. The earlier "legs splayed flat" photos were of an
  **unpowered** dog. Powered at `center`, it stands on its own feet.

  **Fix (no horn re-seat needed):**
  - 9 channels widened by exactly what the gait demands, 6–10°: ch0 max 130→136, ch1 128→138, ch2 62→68,
    ch4 min 48→38, ch6 min 21→15, ch8 max 79→85, ch9 90→96, ch10 132→142, ch11 133→139.
  - **ch5 / ch7 would have needed to go past 180**, which no file edit can create. Instead their *standing*
    was moved off the wall: **ch5 178→172, ch7 180→170**. Each gains the 6°/10° it needed upward and keeps
    153°/69° downward. This replaced the planned horn re-seat.
  - `gait.json` created: `stepLen 10, lift 18, roll 6, standKnee 6, tPhase 0.22`. The old defaults
    (18/28/10/10) demand more travel than the real joints have.

  **`pi/gait.py` changes:** per-channel `NEUTRAL` loaded from `stance.json` (was hardcoded 90 in 7 places),
  per-channel `LIMIT` from `calibration.json` (was a blanket 20–160), `dog.setup(center=False)` (the default
  `center=True` calls `center_all()` and drives all 12 to 90 — its own docstring warns it "will scramble it"),
  and `dog.sync_from_hardware()` before walking.

  **Why the sync matters:** `move_to_pose` interpolates from `current_angle`, which initialises to `[90]*12`.
  Without the sync the first frame throws the dog at 90. `sync_from_hardware()` recovers the true angles from
  the PCA9685 duty registers. **It returns `None` for any channel whose duty is 0**, so calling `relax()`
  first destroys exactly the information the sync needs — relax-then-hand-place does not work.

  **`pi/calibrate.py`:** new per-channel **`loose`** button — `kit.servo[ch].angle = None` (pulse off, shaft
  free to turn by hand) plus `LAST[ch] = None`, because after a hand-turn the commanded angle is a lie and
  the MG995 cannot report its shaft position. Finding a stop by hand beats driving into it; a stop is a stall.

  Verified: `gait.py --dry` → FAILURES 0, `max_feet_up=1` (only one foot off the ground at a time — statically
  stable), all four hips advance to `[138, 58, 180, 142]` before body-pull. `calibration.json` validated: 12
  servos, every one `min ≤ center ≤ max`, all within 0..180.

  All pre-existing json backed up to `json-backup-0922-1141/` (laptop) and `json-backup-0922-0711/` (Pi).

  **PENDING — the first physical walk has NOT happened yet.** Dog to be suspended from a rope, feet off the
  ground, before `gait.py --steps 1`.

  **CAVEAT after any power cycle:** the PCA9685 resets to duty 0, so `sync_from_hardware()` will report
  `0/12` and `current_angle` stays `[90]*12`. The first commanded frame then goes to ~90 (clamped by the lock
  limits: ch2→68, ch7→101, ch8→85) before easing to stance. That is **only safe with the dog unloaded** —
  suspended or on a box. `0/12` after a reboot is expected, not a fault.

- **Gait** — `pi/gait.py`, static crawl (FL→BR→FR→BL), 17 frames/step. 6 invariants × 4 directions pass. Wired into `main.py`, `web_ui.py` and the web UI as `walk / back / turnl / turnr`. The old "walk" button was a static pose; that lie is gone.
- **Safe console** — `pi/console.py`. You run it, you stop it. Startup centering is monkeypatched to a no-op so it never scrambles leg positions again. Reads real angles back off the PCA9685 registers instead of assuming 90. Ctrl+C stops mid-move and holds.
- **3D digital twin** — `pi/templates/twin.html` at `http://robodawg.local:8000/twin`. Drag a leg → the real servo moves. Verified end-to-end in a browser against the Pi.
- **relax** — new in `main.py` + `web_ui.py` + twin: cuts PWM on all 12 channels so the servos go limp instead of fighting you.
- **Geometry, measured off the STLs** (not guessed): roll axis X at Y=±53.5, Z=0.6 · pitch pivot X=±91.8, Z=0.5 · knee at pitch_x−70.6, Z=−70.3 · femur 100.0 · tibia 107.2 · foot rest 151.5 below the hip. Back legs are **not** mirrored front-to-back.
- **All 12 servos homed** (15 Sept) — driven one at a time with a bus check after each, including ch8. The V+ servo rail is live and the old "PCA9685 accepts commands but nothing moves" blocker is disproven: the rail was never dead, it was browning out under load.
- **`pi/loadtest.py`** — the go/no-go power test. Homes all 12, then holds the pose while watching PCA9685 `PRE_SCALE` (`0xFE`): `0x79` = configured at 50 Hz, `0x1E` = the chip lost power, i.e. a brownout and not a wiring fault. Any dropout or reset fails the whole run. `--skip 8` excludes a channel (how ch8 was isolated), `--selfcheck` proves the verdict logic with no hardware attached.
- **Calibration target, read off `gait.py` rather than guessed.** Stance = hip **90** / thigh **90** / knee **100** (`standKnee` 10). Travel the crawl actually demands: hip **80–100** (±`roll` 10), thigh **72–108** (±`stepLen` 18), knee **72–100** (`lift` 28). A joint that cannot reach its end of that range hits a hard stop, stalls, and browns out the rail — which is exactly ch8.

## Blockers
0. **RESOLVED 2026-09-20 — servo rail rebuilt on a 10 A buck.** Root cause found and fixed the same day: the
   servo rail was fed by an **LM2596, a 3 A part**.

   **What was actually built** (differs from the bench-PSU plan below, which was never bought): a 12 V / 4 A
   four-channel supply with all four 1 A positives joined and all four negatives joined (negatives are already a
   common internal rail — confirmed by continuity beep; the per-channel fuses sit on the positive side, so using
   one channel alone would have capped the whole rig at 1 A), feeding an **XL4016-class 10 A / 300 W buck** set
   to **6.3 V** into the PCA9685 V+ terminal. The Pi runs off its own wall charger, *not* the servo rail, so a
   servo stall now sags only the servo rail and the web UI stays up. PCA9685 **VCC goes to Pi pin 1 (3.3 V), not
   5 V** — the board's SDA/SCL pull-ups tie to VCC and the Pi's GPIO is not 5 V tolerant. Ground bonds itself:
   the V+ terminal ground and the header ground are the same net. 6.3 V rather than 6.0 V is deliberate — inside
   the MG995's 4.8-7.2 V window, and a buck sags under load. Watch for PWM jitter from the 3.3 V logic amplitude;
   MG995 usually accepts it.

   *Original analysis, kept because the arithmetic is what settled it:*
   Twelve MG995 draw 5-8 A moving and 20 A+ stalled, so the supply is short by 3-4x — not marginal, wrong by a
   factor. The observed behaviour matches exactly: fine at idle (12 idle servos pull ~0.1 A, which an LM2596 can
   hold) and collapsing the moment several channels drove, which is when web control dropped and the Pi died,
   twice. **Fix is to delete the buck, not upgrade it:** bench PSU at 6.0 V straight into the PCA9685 servo
   terminal, Pi on its own 5 V wall adapter, PSU negative bonded to Pi/PCA9685 ground. The Pi's buck is an LM2596
   too and is also under-rated, so both come out. (**The Pi is a Pi 4, not a Pi 5** — confirmed 2026-09-20 from
   four independent sources: `Cortex-A72`, `brcm,bcm2711`, factory OTP `30:00c03115`, 3.7 GiB RAM. So 3 A is
   enough, not 5 A.) Shopping list: 0-30 V / 0-20 A adjustable
   CC+CV bench supply, and a 5 V/5 A USB-C adapter. Set the PSU current limit to ~8 A during calibration so a
   jammed joint sags the rail instead of cooking a servo - the protection this build has never had.
0. **`estop.cut_pwm()` was lying. FIXED 2026-09-18.** It returned `None` — its success value — whenever no exception was raised, which is *not* the same as "PWM is off". Measured on hardware: `cut_pwm returned: None` while all twelve channels were still pulsing. **A servo (ch3 FR_HIP) stalled and overheated on the strength of that false report.** It now latches the chip's own full-OFF bit (`OFF_H` bit 4) over raw `smbus2` and **reads back to confirm**, returning the list of channels still driven if any. Verified on the Pi: happy path returns `None` with an independent register read showing nothing driven, and a negative test against an empty address returns `bus error (...)` instead of silently passing. `estop.py.bak.before-cutpwm-fix` is the old copy.
1. **ch4 (FR_UPP) and ch5 (FR_LOW) were both seized — motors jammed. Both replaced 2026-09-20.** Two adjacent joints on the *same* leg jamming is not coincidence: the leg was almost certainly driven into a mechanical bind and the servos stalled against it. That is precisely the coupled hip/knee collision Phase 2 exists to map, so Phase 2 is now a prerequisite for driving that leg again, not a nicety. **New horns mean a new mechanical zero on ch4/ch5** (one spline tooth is ~1.4 deg), so any range captured for that leg is only valid for the current horn seating — re-capture if a horn is ever pulled. ch3 (FR_HIP) was not replaced, so its Phase 1 data still stands. The heat was the failing motor's own current draw, not a stall commanded by our code, so it does not indict the limits or the drive path. The lead insulation went soft, so **replace the wire too if it is deformed** — a melted lead can short 6 V across the buck. *Likely one cause, two symptoms:* web control dropped at the same moment, which a shorting winding explains — it sags the servo rail and browns out the PCA9685/Pi. Unproven (that boot's log is gone), but the next occurrence is now recordable: the server logs to `~/robodog/calib.log`, which survives reboot, and `vcgencmd get_throttled` shows whether the Pi rail sagged. **Rule learned the hard way: on any emergency, cut Pi power first — not `estop.py`, not SSH.** Software stop depends on the software still working, which is exactly what is in doubt. Also **ch3 (FR_HIP) overheated 2026-09-17** while stalled. Not yet assessed. Before it is driven again: with power off, turn the horn by hand — smooth with slight resistance means the nylon survived; grinding or free spin means the gears are stripped. This is the same failure mode that cost the dog its servos before.
2. **RESOLVED 2026-09-17 — servo power rebuilt, the dead pack is out of the loop.** Two bucks now run off the battery: one into the PCA9685 screw terminal for the servos, one at **5.02 V** into the Pi through a **USB-C plug** — not the GPIO 5 V pin, which bypasses every protection the Pi has. Evidence the fix is real rather than hopeful:

       vcgencmd get_throttled  ->  0x0                             (no under-voltage since boot)
       GET /health             ->  {"mock":false,"bus_live":true}

   `bus_live: true` is the one that matters: the same probe returned five straight `[Errno 121] Remote I/O error` on the dead pack, which is what pinned the fault on power rather than on wiring or on the chip.

   **Still unverified, do not treat as done:** the servo buck was never put on a meter (target **6.0 V**, never above 7.2 V), and `loadtest.py --hold 60` has not run — so the rail is proven for idle I2C only, *not* for twelve servos holding a pose. Phase 1 stays open until that test passes.

   <details><summary>Original diagnosis — kept, the failure signature is worth rereading</summary>

   Measured 6 V across a 3S pack = **2.0 V/cell**, with a red light on cell 3 (first flagged 12 Sept; a healthy 3S is 11.1-12.6 V). Proven on 15 Sept by watching the failure point walk down the channel list over about 30 minutes as the pack drained: all 12 homed earlier -> 12 channels died at ch8 (7th driven) -> **11 channels with ch8 skipped PASSED a 30 s hold, zero dropouts** -> 12 channels died at ch5 (4th) -> **the identical skip-8 test then died at ch2, the very first channel**. A bad servo does not drift like that; a discharging pack does. ch8 is **exonerated** - driven alone it swept its whole required range 100->72->100 with `PRE_SCALE` steady at `0x79`, and the one passing run was simply a fresher pack, not ch8's absence. The earlier "the blocker is ch8, not the battery" call in this file was wrong and is retracted. **Safety: do not recharge this pack.** Lithium cells taken to 2.0 V are damaged and can swell or vent on charge. Replace it. For the demo use a bench DC supply at **6 V with a 5 A current limit**, `+` to V+ and `-` to GND on the green terminal, battery fully removed; fallback is an old desktop ATX PSU's 5 V rail.

   </details>
3. **RESOLVED 2026-09-17 — the Pi has its own supply now** (second buck → USB-C, 5.02 V). It no longer browns out with the servo rail. Original note: Disconnecting the pack took the Pi down with it - Tailscale reported `robodawg ... offline, last seen 11m ago, tx 1092 rx 0`, matching the moment the battery came off. So every servo brownout also risks rebooting the Pi mid-demo. Give the Pi its own powerbank, separate from the servo rail.
4. **`balance` is unsafe.** IMU baseline roll is **−21.4°** (board mounted tilted) and `main.py: balance()` uses raw roll with no zero offset, so it would drive the hips ~25° immediately. **Do not press balance.** Fix is a one-line offset; say the word.

## Phases
- **Phase 1 — servo power. Rebuilt 2026-09-17, still one gate short of closed.** Two bucks off the battery (servos → PCA9685 terminal; Pi → USB-C at 5.02 V), dead pack out. Idle proof is in: `throttled=0x0`, `bus_live:true`. Two things remain before this phase closes:
  1. ~~Meter the **servo** buck~~ — **DONE 2026-09-20**, set to **6.3 V** on a multimeter with no load attached,
     inside the MG995 4.8-7.2 V window. Voltage was set *before* the servo board was connected.
  2. `python3 loadtest.py --hold 60` must PASS on all 12. Until it does, the rail is proven for idle I2C only — twelve servos holding a pose is a different load entirely.
- **Phase 2 — signs & limits.** Tooling for this landed 2026-09-17 in `pi/calibrate.py` (UI on **:8001**, Pi at `robodawg.local` over ethernet, `robodawg.local` resolves):
  - **FREE MODE** — the slider drives the whole 0–180 servo range and ignores the lock limits, because finding the mechanical stop is the entire point of this tool. `calibration.json` is untouched by this; `main.py` still enforces min/max during the walk.
  - **`⇤ set MIN` / `set MAX ⇥`** — captures the angle currently *commanded* into the min/max box, so no arithmetic and no counting from 90. It is capture, **not** read-back: an MG995 has no position feedback, so the stored number is what we last SENT — which is fine, because that is the same number `main.py` will send later, so that is the number that has to be safe. Drive to the stop, back off a few degrees, *then* press; the stop itself is a stall.
  - `calib._clean()` keeps `min <= max`, so marking MIN above MAX (easy on the inverted right-side channels) just swaps the pair — verified live: sent `112/15`, got back `15/112`. The UI echoes the cleaned values so the swap is visible, not silent.
  - **Set `inv` before hunting min/max.** Limits live in logical space and are applied *before* the invert, so flipping `inv` afterwards moves the same numbers onto the opposite physical end. `DEFAULT_INVERT` is `[F,F,F, T,T,T, F,F,F, T,T,T]`, but the **live `calibration.json` does not match it**: ch0 FL_HIP, ch1 FL_UPP and ch6 BL_HIP are all saved `True` where the left/right pattern says `False`. Whether those are real mounting compensations or stale leftovers cannot be told from the file — settle it with the **mirror test**: send one angle to ch0 and ch3 (then ch6 and ch9); the legs must move as mirror images. Re-run it after any horn is reseated, because remounting is exactly what changes the answer.
  - **Hips captured 2026-09-18 — phase 1 done.** FL 0-178, FR 67-169, BL 0-157, BR 0-173. Every one contains the crawl's hip demand of logical 80-100, so the walk is equally safe on all four despite the spans differing. FR's span is 102 against 157-178 elsewhere; likely a different horn spline, worth remembering if that leg misbehaves later.
  - **Snapshots live on the laptop, not the Pi** (`calib-runs/`), because `💾 Save JSON` overwrites the single `calibration.json` every time: `00-baseline-before-today.json` is the pre-session rollback, `01-hip-only.json` is the hip result. Read **only** ch0/3/6/9 from that file - the other eight were deliberately zeroed to `0-0` so they could not be misread as measurements.
  - ~~**Warning: those eight channels are still `0-0`**~~ — **cleared 2026-09-20.** All 12 channels now carry a
    real range and a real `center`.
  - **Sub-phases 2 and 3 COMPLETE 2026-09-20.** Snapshots: `calib-runs/02-horizontal.json` (hip horizontal),
    `calib-runs/03-vertical.json` (hip vertical), `calib-runs/04-park.json` (park pose, current).
    **The hip was NOT pinned**, contrary to the plan in this file, and that turned out to be correct: `main.py`
    enforces min/max during the walk, so a pinned hip (`min == max`) would freeze the hips and the dog could not
    walk at all. The hip's min/max is instead its real travel envelope, vertical↔horizontal. What the two
    snapshots buy is the **knee and thigh intersection** — the range safe in *both* hip positions, which is what
    the gait must respect:

        FL_UPP 0-157    FR_UPP 19-179    BL_UPP 101-179   BR_UPP 51-177
        FL_LOW 0-62     FR_LOW 19-178    BL_LOW 0-79      BR_LOW 0-133

    Left/right spans differ a lot (FL_LOW 62 against BR_LOW 133). Not yet explained; suspect horn seating. **Do
    not assume left/right symmetry in the gait code.**
  - **Hip angle mapping is per-leg and must be measured, not assumed.** Confirmed on ch9 (BR_HIP): **logical 0 =
    vertical, logical 90 = horizontal.** The other three hips have different spans (FL 0-133, FR 67-84, BL 0-113)
    and their vertical/horizontal angles are *not* the same numbers. **Before any animation or walking code,
    record vertical and horizontal for all four hips and build the leg→servo math off that table** — a single
    shared constant will be wrong on at least three legs. FR_HIP is the tight one at 17° of recorded travel.
  - **ch9 (BR_HIP) has no trim margin below vertical.** Vertical sits at logical 0, the end of the command range,
    so the hip cannot be driven past vertical on that leg. The horn would have to be re-seated ~90° to centre it,
    which was attempted 2026-09-20 and abandoned — not practical without pulling the leg apart. Accepted as-is;
    revisit if the gait ever demands hip < 0 on BR.
  - **`◎ set CTR` button added to `pi/calibrate.py` 2026-09-20.** The tool could capture `min` and `max` but had
    no way to write `center`, so the park pose could not be captured from the UI at all. Four-line patch: a `ctr`
    number box, a `set CTR` button, `'ctr'` in `mark()`, and `center` in the `cfg` message. Backend already
    accepted `center`; only the UI was missing.
  - **All 12 `center` values were junk until 2026-09-20** — every one sat exactly on its own `min` or `max`,
    because `_clean()` clamps `center` into `[min, max]` and nothing ever wrote a measured value. **"Center all"
    was therefore the most dangerous button in the UI**: it drives all 12 servos to `center`, which would have
    slammed every joint to an extreme simultaneously. Now that the centers hold a real park pose, that button is
    safe and is effectively the park button.
  - Open question for the user, unanswered at shutdown: add a `travel = max − min` readout to the status bar? Offered instead of a zero/reset button, which would introduce a third coordinate system (servo / logical / zeroed) on top of the two that already exist.

- **Phase 2 (older plan, superseded by the above) — the twin's job.** For each of the 12 channels: drag it in the twin, watch the real joint. Wrong way → hit `direction`; wrong amount → set `gain`. Snapshot each one. That gives the true `invert[]`/gain table, which is exactly what the gait needs and what no amount of remote reasoning can produce.
- **Phase 3 — stance & first steps.** Apply the Phase-2 table, `stance`, then `step` once with the dog held. Tune `gait.json` (`stepLen / lift / roll / standKnee`) — no restart needed, it re-reads.
- **Phase 4 — demo polish.** IMU zero offset so `balance` works; record a clean walk; the web UI as the demo remote.
  - **Park-on-shutdown — pose CAPTURED 2026-09-20, code still not built.** The 12 `center` values in
    `calibration.json` now *are* the park pose (verified: the dog was sitting in it, every joint within 2° of its
    stored centre). What is missing is only the code that drives it.
    Original note: `home.py` already drives a known pose on *startup* (one servo at a time, and its docstring has the reasoning: position is not discovered, it is *asserted*). Nothing does the reverse: a grep over `pi/*.py` found no `atexit`, no `SIGTERM` handler, no systemd `ExecStop`. Two honest limits when it is built: (a) it can only run on a **graceful** shutdown — yank the battery and no code runs at all; (b) the park pose should be **low and resting, body on the ground**, not standing, because PWM stops at power-off and holding torque goes to zero. Park standing and the dog collapses anyway, which defeats the whole point.

Stretch, only if Phases 1–3 land early: closed-loop pitch trim from the IMU during the swing phase.

---

## 2026-10-02 — dog walks; two blockers left

**Shipped.** Continuous trajectory gait in `pi/gait.py`: `pose_at(phase)` with a per-leg
**symmetric swing window** that *slides* into each channel's real travel instead of
shrinking, a phase clock at duty 0.75, a cosine body lean and a sine knee arc. Stride
**7° → 28° (4×)**. Old `crawl_frames` kept as a fallback. New `pi/teleop.py`
(FastAPI + WebSocket, port 8002): WASD hold-to-go, four live sliders, gait animation,
60 s idle auto-relax. Verified on the Pi: 6 cycles in 14.889 s, zero I2C errors, zero
late samples, `--dry` 0 failures. Backups: `gait.py.bak.pre-traj`, `gait.json.bak.pre-traj`,
`main.py.bak.pre-syncfallback`, `main.py.bak.pre-fulloff`.

**Three bugs found and fixed.**
1. `relax()`-on-exit made the next startup read `synced 0/12` and leave `current_angle`
   at `[90]*12` → a lurch from a pose the dog was never in. Now idle channels seed from
   the calibration `center` (a new `CENTER` list in `main.py`, uppercase because
   `setup(center=True)`'s parameter shadows it).
2. The PCA9685's power-on default is **FULL_OFF, which reads back as duty 65792, not 0**.
   `read_hardware_angles()` tested `duty == 0`, so after any PSU cycle it invented a
   **1762°** position and the next `move_to_pose()` slammed every leg into its lower
   limit. Now `0 < duty < 0xFFFF`.
3. A single transient I2C error killed the whole driver thread. Now 8 retries, then a
   clean `"bus"` reason that the page actually displays — the old message overwrote the
   real cause, which is how an undervoltage fault spent a session looking like a code bug.

### BLOCKER 1 — the Pi browns out under servo load
Putting the dog on the floor spikes servo current, the **Pi's own rail sags**, the I2C
pull-ups go with it, and the bus dies mid-walk as `[Errno 5]`. The PCA9685 answered
**1 of 5 scans** at the worst point and came back at power-on defaults, so its logic rail
had actually dropped out. Remove the load and the bus is **6/6 solid** and
`vcgencmd get_throttled` falls from `0x50005` (under-voltage *live*) to `0x50000`
(sticky bits only). 41 × `Undervoltage detected!` in `dmesg`.

Needed: a real **5 V/3 A** supply for the Pi, plus a **thick dedicated ground** from
PCA9685 GND to the bench PSU negative so servo return current does not run through the
Pi's ground. Test: `get_throttled` must read `0x0` and the `dmesg` count must stop rising.

### BLOCKER 2 — ch7 BL_UPP horn (Saud, 2026-10-03)
`ch7` ctr is **180 = its own max**, so *any* symmetric window forces BL to stand W/2 off
centre — 14° at a 28° window. No slider avoids this; it is geometry. On the floor BL then
holds weight at an angle it was never calibrated for, which is the highest-torque leg,
and **ch8 is one of the two servos that already cooked**.

Same fault on `ch8` BL_LOW (ctr 85 = max) and `ch2` FL_LOW (ctr 160 = max); `ch1` FL_UPP
sits near its min (14 in 0–138) and `ch6` BL_HIP has 6° below it (13, min 7).

Procedure, in this order:
1. **Cut the bench PSU** before touching anything. A powered servo fighting your hand
   strips gears; this build has already lost servos that way.
2. Note which way that channel's 0 and 180 point **before** the horn comes off.
3. Power on, drive the joint to logical 90, then refit the horn with the leg in its
   standing pose — standing should land mid-range, not on a limit.
4. In `calibrate.py` set **min/max FIRST, then ctr**, then Save. `calib.py:43` silently
   clamps ctr into `[min, max]`, so the reverse order throws the ctr away.
5. 25-tooth spline = **14.4°/tooth**, so 7.2° is the worst residual error — one tooth of
   slip is visible.
6. **Re-check `swingSign`.** Refitting a horn can flip which way that thigh swings, and
   one wrong sign makes the dog walk on the spot (see 2026-09-22).
7. Then `gait.py --headroom` and `--dry` to see the new caps, and raise `swingWindow`.

### Also open
- OLED 0x3C/0x3D still never answers **with the bus 6/6 solid and the Pi un-throttled**,
  so it is a separate wiring fault — not the rail.
- `ch11` BR_LOW overheating is still unexplained; unlike ch2/ch7/ch8 it is **not** at a
  limit (ctr 128 in 0–139).
- Bench PSU CC limit still needs setting.
- `home.py --selfcheck` fails: `ch2: home target 100 outside its lock limits 0-62`.
- `sim/robot.py` still carries the wrong-90 neutral assumption in `to_joint()`.

## 2026-10-25 — IMU is trustworthy: repeatability passed, corrupted reads filtered

**Three-stand repeatability passed**, dog on the floor on its own feet. Roll means
−0.01 / +0.04 / +0.17, pitch +2.72 / +1.96 / +1.65, 60/60 samples every run. Run-to-run
spread **0.18° roll / 1.07° pitch**, against the 179° spread of 2026-10-19 — so that
garbage really was the loose `ch2` wire, nothing to do with the sensor or the math.
Within a single hold the noise floor is **one quaternion LSB, 0.007°**: a still dog
genuinely reads bit-stable, and a `spread 0.00` line is real, not stale data. Proven by
sampling the raw sensors in the same loop — accel gave 66 and gyro 71 distinct values per
100 samples, so the chip was never asleep.

### The sign-pinning "fix" was a no-op
`read_roll_pitch()` carried an `if qr < 0: negate all four` block credited with fixing the
179° spread. It cannot have. `quat_to_roll_pitch` builds roll and pitch only from products
of two components and from squares, so it is **already invariant under q → −q** — verified
by arithmetic, output bit-identical with and without. Deleted, with a comment saying why so
it does not come back.

### What was actually wrong: 1-bit I2C corruption that mirrors the dog
About **1% of reads** come back with a bit flipped in the quaternion's w byte —
`qr = −1.00006`, i.e. 0xBFFF where 0x3FFF belongs — while x/y/z keep their true signs.
That is **not** the antipode, so it mirrors the attitude: a true roll −0.615 / pitch +1.224
reads as +0.616 / −1.224. On 3 of 299 samples that is 1.2° of roll and 2.5° of pitch error,
which **clears `balance.py`'s 1.5° deadband** and would have commanded a spurious correction
on roughly every 30th frame of the balance loop.

Fixed with a **median of three reads** in `read_roll_pitch()`. Any single bad sample is
dropped. Measured on hardware, same bus and same moment, unfiltered vs filtered:

| | roll spread | pitch spread | outliers / 300 |
|---|---|---|---|
| unfiltered | 1.1333° | 2.5391° | 1 |
| median-of-3 | 0.0000° | 0.0070° | **0** |

The filter lands the reading on the quantization floor. Confirmed under servo load too —
a fourth stand read roll +0.52 / pitch +2.34, spread 0.00/0.00, 60/60 samples, 0 misses.
`pi/test_read_roll_pitch.py` checks it with a fake IMU and no hardware: a corrupt sample in
any of the three positions is dropped, and the mirror only survives when all three are
corrupt (which proves the test is sensitive).

Cost: 60 I2C reads/s instead of 20 at the 20 Hz balance rate. Reads have never actually
dropped — 0 misses in 600+ samples — so the median never falls back to averaging two.

### Also settled
- Ethernet cable physically pulled and verified: `eth0` gone, wlan0 (192.168.1.34) and
  Tailscale (100.124.57.13) both up, routes clean.
- The chip is a **BNO055 at 0x28**. `main.py` prints "BNO080" — a wrong label, harmless.

### Open
- `balance.py` is still **not calibrated**. Next: `--zero`, then `--calib-axes`.
- Pi still logs under-voltage `0x50005` **while idle**, and it is the prime suspect for the
  marginal I2C above. Measured properly 2026-10-25 with **nothing attached** — no
  `/dev/ttyUSB*` so the LiDAR is unplugged, `No cameras available` so the camera is unplugged,
  `lsusb` showing only root hubs, load average 0.07, ARM clock at its 600 MHz idle floor.
  Sampled at 1 Hz for 30 s it trips in **bursts**: under-voltage live in 4 of 30 samples, with
  the kernel logging `Undervoltage detected!` → `Voltage normalised` every 30–40 s for about
  6 s at a time. So this is **the Pi's own 5 V input** — not the servos (separate bench PSU)
  and not the sensors (neither is connected). Earlier notes framed it as the camera/LiDAR
  phase overloading a shared rail; that was wrong, and the truth is worse: the Pi cannot hold
  its rail while bare. **Next step is physical, not software:** identify what feeds the Pi —
  supply rating and the USB-C cable — because an undersized or lossy lead is the usual cause
  on a Pi 4 (it trips below ~4.63 V). Fix it before the LiDAR/camera go back on, not because
  they cause it.

### Cause found — phone charger on an over-long USB cable (Saud, 2026-10-25)
Saud confirmed the Pi runs off a **phone charger / generic USB adapter** with a USB power
cable **longer than normal**. That is the whole explanation, and no load test is needed.

Drop in a cable is current × resistance. Thin USB cable (28 AWG) runs about 0.2 Ω per metre
per conductor, so a 2 m lead is ~0.8 Ω round trip. The Pi 4 draws roughly 0.6–1 A at idle:

| | drop | arrives at the Pi |
|---|---|---|
| 2 m thin cable @ 1 A | 0.8 V | 5.1 − 0.8 = **4.3 V** |
| 2 m thin cable @ 0.6 A | 0.5 V | 5.1 − 0.5 = **4.6 V** |
| 1 m thick cable @ 1 A | 0.1 V | **5.0 V** |

The trip point is 4.63 V, so the long thin lead **on its own** accounts for the whole symptom.
The charger is the second factor: most do 5 V at 2–2.4 A where the Pi 4 wants **3 A**, and they
sag on a load step. That matches the burst pattern exactly — the rail dips when the CPU ramps
off its 600 MHz idle floor, then recovers once it settles.

**Fix, cheapest first:** (1) swap in the shortest, thickest USB-C cable on hand — free, and may
be sufficient on its own; (2) if it still trips, a proper **5 V/3 A USB-C supply** with a short
captive lead. Do **not** feed the Pi from the bench PSU's 5 V GPIO pins — that bypasses the
polyfuse and the input protection.

This board is **Pi 4 Model B Rev 1.5**, so the early-Pi-4 e-marked-USB-C-cable bug does not
apply; any sound cable will do. Verify with `vcgencmd get_throttled`: bits 0 and 2 must be
gone, i.e. `0x50000` (history only) or `0x0`.

## 2026-10-25 (night) — sim matched to the real dog; a real bug found in balance.py

### Pi rail: fixed
The cable swap worked completely. `vcgencmd get_throttled` reads **`0x0`** on all 30
samples — not even the sticky history bits — and **zero** under-voltage messages in 4.5
hours of uptime. A phone charger on an over-long USB lead was the whole problem, exactly
as the arithmetic predicted.

### The sim was a different robot; now it is this one
`sim/robot.py` assumed "servo 90 is neutral" and carried its own `STAND` fitted by
`find_stance.py`. Both were wrong — the real centres are 133/40/150/88/125/108/28/134/83/
87/134/114, and gait's centre knee is −30° (its mechanical stop) against find_stance's
−97.4°. It now imports `pi/gait.py` and inverts gait's own `to_logical`, so the sim cannot
drift from the robot.

| | before | after |
|---|---|---|
| mapping round-trip | — | **0 failures** |
| stance foot vs hip | — | within **2 mm** |
| stance height | — | **169.3 mm** vs 170 configured |
| planted foot vs target | **192.6 mm** error | **18.3 mm** (the reach-clamped samples) |
| hip asymmetry | smoothed away | FL/BL one-sided travel preserved |

Two faults were in the way. The URDF's thigh lower limit was `0.0` rad, **20.9° tighter
than the real servos**, so the sim clamped the back half of every stance stroke and the
"planted" foot lifted 58 mm off the floor. And this URDF's **fore-aft runs opposite to the
real dog's mounting**: commanding `ik(+u)` put the foot at exactly `−u` for every u, with
the height exact. Every check in the module passed while that was wrong, because stance
has u = 0 and −0 == 0. A regression check now measures whether a planted foot lands on its
target — the check that would have caught it.

**Still open:** with the kinematics right, the sim still walks backward 106 mm over six
cycles and tilts 52°. That is dynamics, and it cannot be settled against the URDF's
**unweighed** masses — 3.494 kg total, guessed, four links at 0.000 kg. **The dog needs
weighing.**

### balance.py had a structural bug, found with fake data
Two sign errors cancelled each other, so the loop moved the right way for the wrong
reason and no hardware test would have revealed it:
- `tilt_heights`' docstring claimed "raising a FOOT lowers that corner". But h is depth
  **below** the hip, so a bigger h **extends** the leg and lifts that corner. Measured:
  +14 mm gives **+14.65°** of roll. `do_calib_axes` had negated its commanded angles
  because of that docstring.
- `correction()` computed dz as "how high the body sits at this leg" and then **added** it
  to h, raising an already-high corner further.

Underneath them sat a real fault. `correction()` returned `base + dz`, an absolute target.
The attitude is a direct function of the four heights, so holding the body level against a
standing lean needs the heights to **hold** an offset — and an absolute target cannot: the
moment the tilt was nulled the target fell back to `base`, the offset was undone, and the
lean came straight back. Against a 3.4/−2.1° lean it **oscillated between 1.8° and 3.7°
forever**. `correction()` now returns an increment that `do_run` accumulates, which settles
at **1.109°**, inside the 1.5° deadband, with a last-eight spread of **0.000**.

`pi/test_balance_math.py` pins all of it down with no hardware: the geometry claim, that
`do_calib_axes` recovers true body angles through a 131°-misaligned sensor, and that the
incremental loop settles where the absolute one oscillates. Passes on the laptop and on
the Pi.

### Next
1. `balance.py --zero` then `--calib-axes` on a flat floor, dog on its feet (~1 h, needs Saud).
2. Weigh the dog and a single leg, then fix the URDF masses and re-check the sim's dynamics.
3. Only then is training on the sim worth anything.
