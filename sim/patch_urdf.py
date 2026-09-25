"""Stock pavlov_mini.urdf -> MG995 build.

The shipped URDF is the ORIGINAL brushless robot: effort=80 Nm per joint.
An MG995 gives ~1 Nm. Training on the stock file teaches the policy motions
the real servos physically cannot make - it stalls them and strips the nylon
gears, which is exactly how this robot broke before. Fix the sim first.
"""
import re
from pathlib import Path

# MG995 @ 6V, from the datasheet. These are the calibration knobs: if the real
# dog is weaker/slower than the sim, lower them - don't touch the gait.
STALL_NM  = 1.0     # 12 kg-cm at 6V, derated to 1.0 for a safety margin
SPEED_RPS = 6.0     # 0.16 s / 60 deg -> 6.5 rad/s, derated

HERE = Path(__file__).parent
src  = HERE / "urdf" / "pavlov_mini.urdf"
dst  = HERE / "urdf" / "pavlov_mg995.urdf"

s = src.read_text()

n_eff = len(re.findall(r'effort="[\d.]+"', s))
s = re.sub(r'effort="[\d.]+"',   f'effort="{STALL_NM}"',   s)
s = re.sub(r'velocity="[\d.]+"', f'velocity="{SPEED_RPS}"', s)

# pybullet's DAE support is patchy; obj_files/ has the same meshes.
# The stock file also writes `filename= "..."` with a space - normalise it.
s, n_mesh = re.subn(r'filename=\s*"\.\./mesh_files/dae_files/([\w]+)\.dae"',
                    r'filename="../mesh_files/obj_files/\1.obj"', s)

missing = [m for m in re.findall(r'obj_files/([\w.]+)"', s)
           if not (HERE / "mesh_files" / "obj_files" / m).exists()]
assert not missing, f"obj missing: {missing}"

dst.write_text(s)
print(f"-> {dst.name}: {n_eff} joints re-rated to {STALL_NM} Nm / {SPEED_RPS} rad/s, "
      f"{n_mesh} meshes -> obj, 0 missing")
