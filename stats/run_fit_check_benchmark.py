#!/usr/bin/env python3
"""Fit/no-fit test set for the verification step (pilot, synthetic).

Question this answers: which "the board does not fit" cases does a full
geometry check catch that a simple size check misses?

Method
  * We build 23 enclosures with CadQuery. For each one we KNOW the right answer
    from how we built it: 11 are built to fit, 12 are built wrong on purpose.
  * Two checkers look at each enclosure (without knowing the label):
      simple_check : the enclosure's OUTER size is larger than the board in x, y
                     and z (what a quick size comparison would do)
      full_check   : the enclosure does not overlap the board envelope, it
                     surrounds the board in x and y, and it has a floor below it
  * We compare each checker with the known answer.

Board envelope (same simplification as run_direct_cadquery.py, NOT certified
data): x in [-42.5, 42.5], y in [-28, 28], z in [0, 17.6] mm.

Design note: in 10 of the 12 wrong cases the OUTER size is still larger than
the board, so the simple check cannot see the problem; in 2 cases the box is
smaller than the board, so it can. This mix is our choice, and the numbers
depend on it. Do not present them as how often each mistake happens.

Limits you must keep when reporting:
  * Synthetic, simple shapes made by us. The "wrong" cases are the kinds of
    mistakes we thought of, not a sample of real failures.
  * The full check here is the board-envelope check, NOT the team's assembly
    check against the Pi 4 STEP model (that file is not in the repository).
  * "simple_check" is our own definition of a quick check; a different
    definition would give different numbers.
  * Because the labels come from construction, this tests whether the checks
    behave as intended on known cases. It does not show how they perform on
    enclosures made by other tools (STL/STEP).

Run:  python stats/run_fit_check_benchmark.py --out fit_check_results.csv
"""
import argparse
import csv
import math
import subprocess
import sys

BOARD_X, BOARD_Y, BOARD_Z = 85.0, 56.0, 17.6
COLLISION_TOL_MM3 = 0.01
EDGE_TOL_MM = 0.01
FLOOR_TOP = -3.0     # top of the floor: board sits on 3 mm standoffs
FLOOR_T = 2.0

# (name, should_fit, description, parameters)
# parameters: inner_x, inner_y, wall, floor_top, top_z (None = open top),
#             cx, cy (cavity offset), post (x, y, size, height) or None, solid
CASES = [
    ("fit_01_clear_0.5", True, "0.5 mm clearance per side, open top", dict(ix=86, iy=57)),
    ("fit_02_clear_1.0", True, "1 mm clearance per side, open top", dict(ix=87, iy=58)),
    ("fit_03_clear_2.0", True, "2 mm clearance per side, open top", dict(ix=89, iy=60)),
    ("fit_04_clear_3.0", True, "3 mm clearance per side, open top", dict(ix=91, iy=62)),
    ("fit_05_lid_19", True, "closed top, lid underside at z=19", dict(ix=87, iy=58, top=19.0)),
    ("fit_06_lid_18.1", True, "closed top, 0.5 mm above the board", dict(ix=87, iy=58, top=18.1)),
    ("fit_07_wall_3", True, "3 mm walls, 2 mm clearance", dict(ix=89, iy=60, wall=3.0)),
    ("fit_08_shift_0.4", True, "cavity shifted 0.4 mm, still clear", dict(ix=87, iy=58, cx=0.4, cy=0.4)),
    ("fit_09_tall_standoff", True, "floor 2 mm lower (taller standoffs)", dict(ix=87, iy=58, floor_top=-5.0)),
    ("fit_10_very_large", True, "very large cavity", dict(ix=95, iy=66)),
    ("fit_11_lid_25", True, "closed top, lid underside at z=25", dict(ix=87, iy=58, top=25.0)),
    ("nofit_01_x_tight", False, "cavity 2 mm narrower than the board in x", dict(ix=83, iy=54)),
    ("nofit_02_y_tight", False, "cavity 2 mm shorter than the board in y", dict(ix=86, iy=54)),
    ("nofit_03_lid_low", False, "lid underside at z=15, inside the board", dict(ix=87, iy=58, top=15.0)),
    ("nofit_04_solid_block", False, "solid block, no cavity", dict(ix=95, iy=66, solid=True)),
    ("nofit_05_shift_3", False, "cavity shifted 3 mm, board hits a wall", dict(ix=87, iy=58, cx=3.0)),
    ("nofit_06_floor_high", False, "floor top at z=+1, pokes into the board", dict(ix=87, iy=58, floor_top=1.0)),
    ("nofit_07_corner_post", False, "6 mm post inside the board footprint", dict(ix=89, iy=60, post=(-38, -24, 6.0, 13.0))),
    ("nofit_08_lid_12", False, "lid underside at z=12", dict(ix=89, iy=60, top=12.0)),
    ("nofit_09_thick_walls", False, "walls so thick the cavity is too small", dict(ix=80, iy=50, wall=5.0)),
    ("nofit_10_shift_y4", False, "cavity shifted 4 mm in y", dict(ix=87, iy=58, cy=4.0)),
    ("nofit_11_small_box", False, "whole box smaller than the board", dict(ix=70, iy=40)),
    ("nofit_12_flat_box", False, "box lower than the board, lid at z=5", dict(ix=87, iy=58, top=5.0)),
]

CHILD = r'''
import json, sys
import cadquery as cq
BX, BY, BZ, FLOOR_T = 85.0, 56.0, 17.6, 2.0

def build(p):
    ix, iy = p["ix"], p["iy"]
    wall = p.get("wall", 2.0)
    floor_top = p.get("floor_top", -3.0)
    top = p.get("top")
    cx, cy = p.get("cx", 0.0), p.get("cy", 0.0)
    ox, oy = ix + 2 * wall, iy + 2 * wall
    z0 = floor_top - FLOOR_T
    z1 = (top + 2.0) if top is not None else (floor_top + 30.0)
    outer = (cq.Workplane("XY").box(ox, oy, z1 - z0, centered=(True, True, False))
             .translate((cx, cy, z0)))
    if p.get("solid"):
        return outer
    cav_top = top if top is not None else z1 + 1.0
    cavity = (cq.Workplane("XY").box(ix, iy, cav_top - floor_top, centered=(True, True, False))
              .translate((cx, cy, floor_top)))
    shell = outer.cut(cavity)
    post = p.get("post")
    if post:
        px, py, size, height = post
        pc = (cq.Workplane("XY").box(size, size, height, centered=(True, True, False))
              .translate((px, py, floor_top)))
        shell = shell.union(pc)
    return shell

p = json.loads(sys.argv[1])
out = {"error": ""}
try:
    enc = build(p)
    solids = enc.solids().vals()
    comp = cq.Compound.makeCompound(solids)
    bb = comp.BoundingBox()
    board = cq.Workplane("XY").box(BX, BY, BZ, centered=(True, True, False))
    inter = cq.Workplane("XY").newObject([comp]).intersect(board)
    coll = sum(s.Volume() for s in inter.solids().vals())
    out.update(xlen=bb.xlen, ylen=bb.ylen, zlen=bb.zlen,
               xmin=bb.xmin, xmax=bb.xmax, ymin=bb.ymin, ymax=bb.ymax, zmin=bb.zmin,
               collision=coll, valid=all(s.isValid() for s in solids))
except Exception as e:
    out["error"] = (type(e).__name__ + ": " + str(e))[:200]
print("RESULT_JSON " + json.dumps(out))
'''


def run_case(params):
    import json
    r = subprocess.run([sys.executable, "-I", "-c", CHILD, json.dumps(params)],
                       capture_output=True, text=True, timeout=120)
    for line in reversed(r.stdout.splitlines()):
        if line.startswith("RESULT_JSON "):
            return json.loads(line[len("RESULT_JSON "):])
    return {"error": "child crashed: " + (r.stderr.strip().splitlines() or ["?"])[-1][:200]}


def simple_check(m):
    return m["xlen"] > BOARD_X and m["ylen"] > BOARD_Y and m["zlen"] > BOARD_Z


def full_check(m):
    t = EDGE_TOL_MM
    contains = (m["xmin"] <= -BOARD_X / 2 + t and m["xmax"] >= BOARD_X / 2 - t
                and m["ymin"] <= -BOARD_Y / 2 + t and m["ymax"] >= BOARD_Y / 2 - t
                and m["zmin"] < -t)
    return bool(m["valid"] and m["collision"] <= COLLISION_TOL_MM3 and contains)


def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def fmt(k, n):
    lo, hi = wilson(k, n)
    return "%d/%d (95%% CI %.0f-%.0f%%)" % (k, n, 100 * lo, 100 * hi)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--out", default="fit_check_results.csv")
    a = ap.parse_args()

    pre = subprocess.run([sys.executable, "-I", "-c", "import cadquery"],
                         capture_output=True, text=True)
    if pre.returncode != 0:
        print("Stopped: CadQuery is not available in this Python:",
              (pre.stderr.strip().splitlines() or ["?"])[-1])
        print("Use the project's venv: <project>/venv/bin/python stats/run_fit_check_benchmark.py")
        return 1

    rows = []
    for name, should_fit, desc, params in CASES:
        m = run_case(params)
        if m.get("error"):
            print("%-24s ERROR %s" % (name, m["error"]))
            rows.append({"case": name, "should_fit": should_fit, "description": desc,
                         "error": m["error"]})
            continue
        s, f = simple_check(m), full_check(m)
        rows.append({"case": name, "should_fit": should_fit, "description": desc,
                     "outer_x": round(m["xlen"], 2), "outer_y": round(m["ylen"], 2),
                     "outer_z": round(m["zlen"], 2),
                     "collision_mm3": round(m["collision"], 3),
                     "simple_says_fit": s, "full_says_fit": f,
                     "simple_correct": s == should_fit, "full_correct": f == should_fit,
                     "error": ""})
        print("%-24s should_fit=%-5s simple=%-5s full=%-5s %s" % (
            name, should_fit, s, f,
            "" if (s == should_fit and f == should_fit) else
            "<-- " + ("simple wrong " if s != should_fit else "") +
            ("FULL WRONG" if f != should_fit else "")))

    cols = ["case", "should_fit", "description", "outer_x", "outer_y", "outer_z",
            "collision_mm3", "simple_says_fit", "full_says_fit",
            "simple_correct", "full_correct", "error"]
    with open(a.out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)

    ok = [r for r in rows if not r["error"]]
    if len(ok) != len(rows):
        print("\n%d case(s) failed to build, so the numbers below are incomplete." %
              (len(rows) - len(ok)))
    bad = [r for r in ok if not r["should_fit"]]
    good = [r for r in ok if r["should_fit"]]
    print("\nSummary (%d cases: %d built to fit, %d built wrong)" % (len(ok), len(good), len(bad)))
    for label, key in (("simple size check", "simple_says_fit"), ("full overlap check", "full_says_fit")):
        fa = sum(1 for r in bad if r[key])        # said fit, but should not
        fr = sum(1 for r in good if not r[key])   # said no fit, but should
        corr = sum(1 for r in ok if r[key] == r["should_fit"])
        print("  %-20s correct %s | accepted a misfit: %s | rejected a good fit: %s" % (
            label, fmt(corr, len(ok)), fmt(fa, len(bad)), fmt(fr, len(good))))
    print("Results written to", a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
