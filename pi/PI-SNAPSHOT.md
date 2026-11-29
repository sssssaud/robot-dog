# robot-dog-pi — the Pavlov Mini controller, exactly as it ran

A byte-for-byte snapshot of `/home/senpai/robodog` from the robot's Raspberry Pi
SD card, taken **2026-11-20**. This is the machine's working state: the control
stack, the measured calibration, every calibration backup, the run logs and the
web UI.

Companion repository: `sssssaud/robot-dog` (the development repo, with the
simulation and the documentation).

## What is here

| Path | What |
|---|---|
| `*.py` | the control stack — 34 modules (see `HANDOVER.md`) |
| `calibration.json` | the measured per-servo table the robot actually runs on |
| `calibration.json.*` | every earlier calibration, dated, as recorded |
| `gait.json` | stance height, stride, lift, cycle rate, duty |
| `imu_zero.json` | IMU offset and the measured sensor-to-body matrix |
| `*.bak.*` | the change history of each file, kept at every risky edit |
| `logs/` | calibration session and snapshot records |
| `src/`, `templates/`, `static/` | the browser control panel, including `robodog.glb` |
| `HANDOVER.md` / `.pdf` | the engineering record — read this first |
| `pavlov-mini.pdf` | the technical description of the machine |

## What is deliberately NOT here

- `.venv/` (68 MB, rebuildable) — restore it with `uv sync`; `pyproject.toml`
  and `uv.lock` are both included, so the environment is reproducible exactly.
- Anything outside this folder. The SD card also carries the operating system,
  **saved Wi-Fi credentials** and SSH host data. None of that belongs in a
  repository and none of it was copied.

## Restoring onto a Pi

```bash
# copy this folder to /home/<user>/robodog on the card, then on the Pi:
cd ~/robodog
uv sync                      # rebuilds the environment from uv.lock
vcgencmd get_throttled       # must read 0x0 before anything else
uv run python gait.py --dry  # replays the gait with no hardware attached
```

Read `HANDOVER.md` before powering the robot on. It explains, among other
things, why the bench PSU switch is the only real emergency stop and why two
servos have already been lost to forgetting that.

## Two files replaced in this snapshot

The source folder carried its own `README.md` and `.gitignore`. Both were
replaced here, and both were trivial, so nothing was lost:

- `README.md` on the card was **0 bytes** (empty). The file above is new.
- `.gitignore` on the card contained exactly one line, `.venv/__pycache__`.
  The `.gitignore` here is a superset that covers the same paths.

Every other file is byte-for-byte identical to the card; this was verified by
comparing md5 sums across all 96 files before the card was altered.
