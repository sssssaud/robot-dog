"""Diff two calibration.json files and flag anything the save may have clamped."""
import json
import sys

a = json.load(open(sys.argv[1]))["servos"]
b = json.load(open(sys.argv[2]))["servos"]
KEYS = ("min", "max", "center", "trim", "invert")

print(" ch  name       OLD min/max/ctr      NEW min/max/ctr     changed")
n = 0
for o, q in zip(a, b):
    diff = [k for k in KEYS if o[k] != q[k]]
    if diff:
        n += 1
    mark = ",".join(diff) if diff else "-"
    print("{:3d}  {:8s}  {:4} {:4} {:4}   ->   {:4} {:4} {:4}    {}".format(
        o["ch"], o["name"], o["min"], o["max"], o["center"],
        q["min"], q["max"], q["center"], mark))

print("\n{} channel(s) changed".format(n))

bad = [q for q in b if not q["min"] <= q["center"] <= q["max"]]
print("centres outside their own limits:", [q["ch"] for q in bad] or "none")
pinned = [(q["ch"], q["name"]) for q in b if q["center"] in (q["min"], q["max"])]
print("centres sitting ON a limit (zero travel that way):",
      ", ".join("ch{} {}".format(c, nm) for c, nm in pinned) or "none")
