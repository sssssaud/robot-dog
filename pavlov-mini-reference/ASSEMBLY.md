# Pavlov Mini — assembly reference & fit diagnosis

Pulled from https://gitlab.com/anflores/pavlov_mini (cloned 2026-09-09, branch `master`).

---

## 1. The honest answer on videos

**There is no step-by-step assembly video for Pavlov Mini.** The author never made one.
Everything that exists, ranked by how useful it actually is:

| # | Source | What it is | Use it for |
|---|--------|-----------|-----------|
| 1 | `pavlov_mini_assembly.blend` (in this folder) | **The author's own full assembly, every part in its final position.** He explicitly points to this instead of instructions. | **This is your assembly manual.** Open in Blender, isolate parts, measure. |
| 2 | `animation/3d_printed_parts.gif` / `.avi` | 12.5 s, 1080p turntable of the assembled robot, top cover lifted off | Seeing the finished stack-up and how the covers sit |
| 3 | [How to Design a DIY Quadruped Robot](https://www.youtube.com/watch?v=SU3fmMUz9Zg&t=206s) — Androtics, Aug 2021 | Design walkthrough for **Pavlov Mini**. Linked from `3D_printing.md`. Timestamp 3:26 is where the repo points you. | Design intent, joint architecture |
| 4 | [Pavlov project: Building a quadruped robot](https://www.youtube.com/playlist?list=PLr-DGLugnP8bxUhvPvDsyE6ebukKmttTX) — Androtics, 2017 | 5-part series on the **ORIGINAL Pavlov**, not Mini. Includes **#3 Assembly: paws** and **#4 Assembly: torso**. | Closest thing to real assembly footage. Different, larger robot — but same belt-driven knee + 25T disk + bearing architecture. Watch for *technique*, not part shapes. |
| 5 | [Hackaday project page](https://hackaday.io/project/182651-ros-integrated-quadruped-robot-pavlov-mini) | Overview, component table | Cross-checking quantities |

Playlist episodes (2017, original Pavlov):
- #1 Design and components — `G0xdYyJzbJE`
- #2 Robot model and Kinematics — `QiyizACekdk`
- #3 **Assembly: paws** — `9E0BJuOAEAQ`
- #4 **Assembly: torso** — `7ovlziWKt-w`
- #5 Electronics — `4LQ_KjGd41k`

Pre-rendered views from the .blend are in `renders/` if you don't want to open Blender:
`A1–A4` whole robot, `B1–B3` one full leg, `C1–C2` hip+femur joint, `D1–D3` the hip part alone.

---

## 2. Why it doesn't fit — measured, not guessed

I measured the servo pockets directly out of the STL geometry (opposing parallel wall
planes, clustered at 0.05 mm):

| Part | Pocket width | Pocket length |
|------|-------------|--------------|
| `hips/hip_fl.stl` | **21.40 mm** | **41.50 mm** |
| `body/body_fl.stl` | **20.90 mm** | **41.40 mm** |
| `femurs/femur_r_b.stl` | **21.20 mm** | ~41.5 mm |

The servo those pockets were cut for is in `price_list.ods` — an AliExpress
9imod brushless, **45 kg·cm, 270°**, ~€39 each. Published body size:

```
designed servo   40.0 x 20.0 x 39.8 mm   ->  ~1.0-1.4 mm clearance. Correct.
your MG996R      40.7 x 19.7 x 42.9 mm   ->  +0.7 mm longer, +3.1 mm TALLER
```

**Three consequences, in order of how badly they bite:**

1. **270° vs 180°.** MG996R tops out around 180°. Pavlov Mini's kinematics assume
   270°. Even if every part fitted perfectly, the legs cannot reach the commanded
   angles. This is the one that has no mechanical workaround.
2. **+3.1 mm of servo height** moves the output shaft — and therefore the 25T disk —
   3 mm out of plane relative to the 37 mm bearing it is supposed to be concentric
   with. That is exactly the "it goes together but nothing lines up" symptom.
3. **0.7 mm length clearance** is inside normal 3D-print tolerance. Any elephant's
   foot or over-extrusion and the servo simply will not drop into the pocket.

---

## 3. Other things I found in your BOM that will bite

- **Tibias and feet are LEFT/RIGHT mirrors, not FRONT/BACK.** Your parts doc lists
  "Tibia – Front ×2 / Tibia – Back ×2" and "Feet – Front ×2 / Feet – Back ×2".
  The repo has `tibia_l` ×2, `tibia_r` ×2, `foot_l` ×2, `foot_r` ×2. If you printed
  four of the same handedness, two legs will never assemble. **Check this first —
  it's the cheapest thing to verify and a very common cause of "won't fit."**
- **Femur A and B are a sandwich pair, not alternatives.** Each leg needs one
  `femur_?_a` AND one `femur_?_b`; they clamp the belt and pulley between them.
- **Two parts missing from your print list:** `body/face.stl` and
  `body/front_cover_connector_from_below.stl`.
- **Heat-set threaded inserts ×16** (4 per leg, to retain the 7 mm belt-tension
  bearings) are in the repo BOM but not in yours.
- `3D_printing.md` has a doc bug: it links feet as `tibias/foot_l.stl`. They actually
  live in `feet/`. Both are in `stl/` here.

---

## 4. What the author says to do before printing anything else

> "I first recommend to print one test femur part (`femurs/femur_r_b.stl`) and see how
> the bearings fit. If you think the bearings are too loose, you will need to modify
> the mesh files of all hips and femurs before printing. If the hole is too small,
> you can always use sandpaper to enlarge it."

---

## 5. Suggested next steps — pick one

**Option A — make MG996R work (cheap, compromises the design).**
Re-model the servo pockets in the hips, femurs and body for 40.7 × 19.7 × 42.9 mm,
and re-derive the leg kinematics for ~180° of travel. You will lose the gait's range
of motion; the MPC/force controller in the repo assumes otherwise. Realistically this
becomes your own robot that reuses Pavlov's shells.

**Option B — buy the servos the design targets (~€470 for 12).**
Everything in `stl/` then fits as drawn, and the repo's control code is usable as-is.
This is the only path where the published files are correct without modification.

**Option C — verify before spending anything.**
Print one `femurs/femur_r_b.stl` and one `hips/hip_fl.stl`. Test-fit a 7 mm bearing,
a 37 mm bearing and one MG996R. That gives you real numbers from *your* printer, and
tells you whether A is even viable. Costs a few hours and ~50 g of filament.

I'd start with C regardless of where you land — and check the left/right tibia issue
in section 3 today, because that one may be the whole problem.

---

## Folder contents

```
ASSEMBLY.md                  this file
pavlov_mini_assembly.blend   the authoritative assembly (open in Blender)
renders/                     12 pre-rendered views from that .blend
animation/                   the author's assembly turntable (gif + avi)
stl/                         all 33 printable parts
3D_printing.md               upstream print guide
components.md                upstream BOM
README.md                    upstream project readme
```
