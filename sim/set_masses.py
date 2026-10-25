"""Push the masses in masses.json into the URDF, inertia included.

The URDF's masses were guessed and never weighed, which is why the sim's
dynamics cannot be trusted yet (its kinematics are verified separately, by
robot.py's self-check). This keeps the numbers in one editable place: change
masses.json, run this, re-run the sim.

Inertia is scaled with the mass. A link's inertia tensor is mass x a purely
geometric term, so for unchanged geometry it scales linearly - leaving the old
tensor behind while changing the mass would make the body resist rotation as if
it were still 2 kg.
"""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
URDF = HERE / "urdf" / "pavlov_mg995.urdf"
CFG = HERE / "masses.json"

# link name pattern -> which key in masses.json sets it
RULES = (
    (re.compile(r"^base_link$"), "body_kg"),
    (re.compile(r"^lidar_link$"), "lidar_kg"),
    (re.compile(r"^hip_(fl|fr|bl|br)_link$"), "hip_kg"),
    (re.compile(r"^femur_(fl|fr|bl|br)_link$"), "femur_kg"),
    (re.compile(r"^tibia_(fl|fr|bl|br)_link$"), "tibia_kg"),
    (re.compile(r"^feet_(fl|fr|bl|br)$"), "foot_kg"),
)


def key_for(name):
    for pat, key in RULES:
        if pat.match(name):
            return key
    return None


def apply(cfg, text, verbose=True):
    total = 0.0
    rows = []

    def one_link(m):
        nonlocal total
        name, body = m.group(1), m.group(2)
        key = key_for(name)
        mm = re.search(r'mass value="([^"]+)"', body)
        if key is None or mm is None:
            return m.group(0)
        old = float(mm.group(1))
        new = float(cfg[key])
        total += new
        rows.append((name, old, new))
        # mass
        body = re.sub(r'mass value="[^"]+"', f'mass value="{new:.4f}"', body, count=1)
        # inertia scales with mass for unchanged geometry
        if old > 0:
            k = new / old
            body = re.sub(r'(i[xyz][xyz]=")([-0-9.eE+]+)(")',
                          lambda g: f'{g.group(1)}{float(g.group(2))*k:.6f}{g.group(3)}',
                          body)
        elif new > 0:
            print(f"  WARN {name} had mass 0, so its inertia cannot be scaled - "
                  f"left as written")
        return f'<link name="{name}">{body}</link>'

    out = re.sub(r'<link name="([^"]+)">(.*?)</link>', one_link, text, flags=re.S)
    if verbose:
        print(f"{'link':22s} {'old':>8s} {'new':>8s}")
        for name, old, new in rows:
            flag = "" if abs(old - new) < 1e-9 else "   <-"
            print(f"{name:22s} {old:8.3f} {new:8.4f}{flag}")
        print(f"{'TOTAL':22s} {'':>8s} {total:8.3f} kg")
        if not cfg.get("_measured", False):
            print("\nthese are ESTIMATES - masses.json says _measured: false. "
                  "Weigh the dog and set it true.")
    return out, total


def main():
    cfg = json.loads(CFG.read_text())
    text = URDF.read_text()
    out, total = apply(cfg, text)
    if "--dry" in sys.argv:
        print("\n--dry: urdf not written")
        return 0
    bak = URDF.with_suffix(".urdf.bak.pre-setmasses")
    if not bak.exists():
        bak.write_text(text)
        print(f"\nbacked up -> {bak.name}")
    URDF.write_text(out)
    print(f"written -> {URDF.name}  (total {total:.3f} kg)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
