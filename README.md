# robot-dog — Pavlov Mini

A 12-servo quadruped robot dog built from scratch: Raspberry Pi 4 driving a
PCA9685 servo controller (12 channels) and a BNO055 IMU over I²C.

The robot stands up on its own, walks a crawl gait, measures its own attitude
and levels itself by adjusting individual foot heights.

## Start here

| Document | What it is |
|---|---|
| [`docs/pavlov-mini.pdf`](docs/pavlov-mini.pdf) | **Technical description** — 15 pages: architecture, the measured calibration, foot-space kinematics, the gait, attitude sensing and balance, the simulation |
| [`docs/HANDOVER.md`](docs/HANDOVER.md) | **Engineering handover** — every fault found during the build, its measured root cause, how it was proven, what is still open, and the traps that cost time. Read this before powering anything on. |
| [`STATUS.md`](STATUS.md) | the long-form running log, dated |

If you are picking this project up, read `docs/HANDOVER.md` first. It is written
so you do not have to repeat the work that produced it.

## Layout

| Path | What |
|---|---|
| `firmware/` | microcontroller code |
| `pi/` | Raspberry Pi control stack |
| `sim/` | simulation assets — STL / OBJ / DAE meshes |
| `calib-runs/` | recorded servo calibration runs |
| `pavlov-mini-reference/` | reference design material (CAD, animation) |
| `pic/` | build photos |
| `docs/` | the technical description and the engineering handover |
| `tools/` | helper scripts |

## Hardware

Pi 4 → PCA9685 @ `0x40` (12 servos) + BNO055 @ `0x28`.
Legs FL / FR / BL / BR, three joints each: HIP (roll), UPP (pitch), LOW (knee).
FR and BR channels are inverted — see the channel table in `STATUS.md`.

## Running it

```bash
cd pi
uv sync                      # rebuilds the environment from uv.lock
vcgencmd get_throttled       # on the Pi: must read 0x0 before anything else
uv run python gait.py --dry  # replays the whole gait with no hardware attached
```

`.venv/` is not tracked (242 MB); `pyproject.toml` and `uv.lock` are, so the
environment restores exactly.

**Before powering the robot on:** the bench PSU switch is the only real
emergency stop, and servos stay energised after a script exits unless it
relaxes them. Both are explained in `docs/HANDOVER.md`.
