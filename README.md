# robot-dog — Pavlov Mini

A 12-servo quadruped robot dog built from scratch: Raspberry Pi 4 driving a
PCA9685 servo controller (12 channels) and a BNO055 IMU over I²C.

**Current state, calibration tables, channel map and roadmap live in
[`STATUS.md`](STATUS.md)** — that is the working document, not this file.

## Layout

| Path | What |
|---|---|
| `firmware/` | microcontroller code |
| `pi/` | Raspberry Pi control stack |
| `sim/` | simulation assets — STL / OBJ / DAE meshes |
| `calib-runs/` | recorded servo calibration runs |
| `pavlov-mini-reference/` | reference design material (CAD, animation) |
| `pic/` | build photos |

## Hardware

Pi 4 → PCA9685 @ `0x40` (12 servos) + BNO055 @ `0x28`.
Legs FL / FR / BL / BR, three joints each: HIP (roll), UPP (pitch), LOW (knee).
FR and BR channels are inverted — see the channel table in `STATUS.md`.

## Note

`.venv/` is not tracked (242 MB). Recreate it locally before running the Pi code.
