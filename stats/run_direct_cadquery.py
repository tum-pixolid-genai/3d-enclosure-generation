#!/usr/bin/env python3
"""Baseline: let the SAME local model write CadQuery directly (no gate, no fixed
geometry module, no assembly check) and measure what comes out.

Why: our pipeline is  request -> design spec -> capability gate -> fixed CAD
code -> assembly check.  The natural question is whether all that is needed, or
whether asking the model to write the CAD code itself is just as good.  This
script produces the "direct" side of that comparison on the Pi 4 tasks.

What is measured per task (see the CSV columns):
  runs            the code executed and left a non-empty `result` solid
  solid_valid     every solid passes CadQuery's validity check
  collision_mm3   volume where the enclosure overlaps the board envelope
  contains_board  the enclosure surrounds the envelope in x/y and has a floor
  fits            runs AND solid_valid AND collision ~ 0 AND contains_board
  claims_done     always True here: the direct method never says "I can't"
  silent_failure  claims_done AND NOT fits   (the "false done" of this method)

Board envelope (a simplification, NOT certified fit data): the box
x in [-42.5, 42.5], y in [-28, 28], z in [0, 17.6] mm, i.e. the 85 x 56 mm PCB
footprint with the 17.6 mm height from geometry/board_data.py. The prompt tells
the model this frame, so the model does not have to guess coordinates.

NOT checked in this version: ports, lid, wall-mount holes, wall thickness,
standoffs/screw holes. "fits" therefore only says "the board would fit inside",
not "the design matches every part of the request".

Safety: the model's code is executed on this computer, each task in its own
short-lived process with a time limit. Run it only with code from your own
local model.

Run (use the project's venv, it has cadquery):
  python stats/run_direct_cadquery.py --selftest
  python stats/run_direct_cadquery.py --tasks benchmark/tasks.json \
      --model qwen3:4b-instruct --port 11434 --out direct_cadquery_results.csv
"""
import argparse
import csv
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

# ---- board envelope (mm) ---------------------------------------------------
BOARD_X = 85.0
BOARD_Y = 56.0
BOARD_Z = 17.6
COLLISION_TOL_MM3 = 0.01
EDGE_TOL_MM = 0.01

PROMPT = """You write CadQuery code (Python, cadquery 2.x, units in millimetres).

Task: {request}

Board: Raspberry Pi 4. Treat the board as a box with these exact limits:
  x from -42.5 to 42.5, y from -28 to 28, z from 0 to 17.6.
The underside of the circuit board is at z = 0. The four mounting holes are at
(x, y) = (-39, -24.5), (-39, 24.5), (19, -24.5), (19, 24.5).
The board rests on 3 mm standoffs, so the top of the enclosure floor is at z = -3.

Rules:
- Build one enclosure (and a lid if the task asks for one).
- The enclosure walls must surround the board box and must not cut into it.
- Put the final shape in a variable named `result`. It must be a cq.Workplane.
- Start with: import cadquery as cq
- Answer with ONE python code block and nothing else.
"""

# Child process: runs the model's code and prints one JSON line.
CHILD = r'''
import json, sys, traceback
out = {"runs": False, "error": ""}
try:
    import cadquery as cq
    code = open(sys.argv[1], encoding="utf-8").read()
    ns = {"cq": cq, "cadquery": cq, "__name__": "__generated__"}
    exec(compile(code, "generated.py", "exec"), ns)
    res = ns.get("result")
    if res is None:
        raise ValueError("no variable named result")
    if isinstance(res, cq.Workplane):
        solids = res.solids().vals()
    elif hasattr(res, "Solids"):
        solids = res.Solids()
    else:
        raise ValueError("result is not a Workplane or Shape")
    if not solids:
        raise ValueError("result contains no solid")
    out["runs"] = True
    out["n_solids"] = len(solids)
    out["solid_valid"] = all(s.isValid() for s in solids)
    out["volume_mm3"] = round(sum(s.Volume() for s in solids), 3)
    comp = cq.Compound.makeCompound(solids)
    bb = comp.BoundingBox()
    out["bbox"] = [round(v, 3) for v in (bb.xmin, bb.xmax, bb.ymin, bb.ymax, bb.zmin, bb.zmax)]
    bx, by, bz = float(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4])
    board = cq.Workplane("XY").box(bx, by, bz, centered=(True, True, False))
    enc = cq.Workplane("XY").newObject([comp])
    inter = enc.intersect(board)
    out["collision_mm3"] = round(sum(s.Volume() for s in inter.solids().vals()), 6)
    tol = float(sys.argv[5])
    out["contains_board"] = bool(
        bb.xmin <= -bx / 2 + tol and bb.xmax >= bx / 2 - tol
        and bb.ymin <= -by / 2 + tol and bb.ymax >= by / 2 - tol
        and bb.zmin < -tol)
except Exception as e:
    out["error"] = (type(e).__name__ + ": " + str(e))[:300]
print("RESULT_JSON " + json.dumps(out))
'''

SELFTEST_GOOD = '''import cadquery as cq
# open-top box: floor top at z=-3, walls 2 mm, 1 mm clearance around the board
w, l = 85 + 2 + 4, 56 + 2 + 4
outer = cq.Workplane("XY").box(w, l, 30, centered=(True, True, False)).translate((0, 0, -5))
inner = cq.Workplane("XY").box(w - 4, l - 4, 40, centered=(True, True, False)).translate((0, 0, -3))
result = outer.cut(inner)
'''
SELFTEST_TOO_SMALL = '''import cadquery as cq
# cavity is smaller than the board: must be reported as a misfit
outer = cq.Workplane("XY").box(70, 40, 30, centered=(True, True, False)).translate((0, 0, -5))
inner = cq.Workplane("XY").box(66, 36, 40, centered=(True, True, False)).translate((0, 0, -3))
result = outer.cut(inner)
'''
SELFTEST_BAD_CODE = "import cadquery as cq\nresult = cq.Workplane('XY').noSuchMethod()\n"


def extract_code(text):
    m = re.findall(r"```(?:python|py)?\s*\n(.*?)```", text, flags=re.S | re.I)
    if m:
        return max(m, key=len).strip() + "\n"
    open_fence = re.search(r"```(?:python|py)?[ \t]*\n(.*)\Z", text, flags=re.S | re.I)
    if open_fence:  # answer was cut off: keep what was written, without the fence line
        return open_fence.group(1).strip() + "\n"
    if "import cadquery" in text:
        return text.strip() + "\n"
    return ""


def ask_ollama(prompt, model, port, timeout_s, num_predict=8000):
    body = json.dumps({
        "model": model, "prompt": prompt, "stream": False,
        "options": {"temperature": 0, "seed": 0, "num_predict": num_predict},
    }).encode()
    req = urllib.request.Request(
        "http://127.0.0.1:%d/api/generate" % port, data=body,
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout_s) as r:
        return json.loads(r.read().decode())["response"]


def evaluate(code, work_dir, name, timeout_s):
    path = os.path.join(work_dir, name + ".py")
    with open(path, "w", encoding="utf-8") as f:
        f.write(code)
    child = os.path.join(work_dir, "_child.py")
    with open(child, "w", encoding="utf-8") as f:
        f.write(CHILD)
    try:
        p = subprocess.run(
            [sys.executable, "-I", child, path, str(BOARD_X), str(BOARD_Y),
             str(BOARD_Z), str(EDGE_TOL_MM)],
            capture_output=True, text=True, timeout=timeout_s, cwd=work_dir)
    except subprocess.TimeoutExpired:
        return {"runs": False, "error": "timeout after %ds" % timeout_s}
    for line in reversed(p.stdout.splitlines()):
        if line.startswith("RESULT_JSON "):
            return json.loads(line[len("RESULT_JSON "):])
    return {"runs": False,
            "error": "child crashed: " + (p.stderr.strip().splitlines() or ["?"])[-1][:200]}


def judge(m):
    runs = bool(m.get("runs"))
    valid = bool(m.get("solid_valid")) if runs else False
    coll = m.get("collision_mm3")
    contains = bool(m.get("contains_board")) if runs else False
    fits = runs and valid and coll is not None and coll <= COLLISION_TOL_MM3 and contains
    return {"runs": runs, "solid_valid": valid, "collision_mm3": coll,
            "contains_board": contains, "fits": fits,
            "claims_done": True, "silent_failure": not fits}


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
    return "%d/%d = %.0f%% (95%% CI %.0f-%.0f%%)" % (k, n, 100 * k / max(n, 1), 100 * lo, 100 * hi)


def preflight():
    """Stop early if CadQuery cannot be imported by this Python."""
    try:
        r = subprocess.run([sys.executable, "-I", "-c", "import cadquery"],
                           capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        return "importing cadquery timed out"
    if r.returncode != 0:
        return (r.stderr.strip().splitlines() or ["import cadquery failed"])[-1]
    return ""


def selftest():
    print("Self-test: checks that the CadQuery evaluator itself works.")
    problem = preflight()
    if problem:
        print("CadQuery is not available in this Python:", problem)
        print("Use the project's venv: <project>/venv/bin/python stats/run_direct_cadquery.py --selftest")
        return 1
    ok = True
    with tempfile.TemporaryDirectory() as d:
        cases = [("good box", SELFTEST_GOOD, True),
                 ("cavity too small", SELFTEST_TOO_SMALL, False),
                 ("broken code", SELFTEST_BAD_CODE, False)]
        for label, code, expect_fit in cases:
            r = judge(evaluate(code, d, "selftest", 60))
            passed = r["fits"] == expect_fit
            ok &= passed
            print("  %-18s fits=%-5s expected=%-5s %s" %
                  (label, r["fits"], expect_fit, "OK" if passed else "WRONG"))
    print("SELF-TEST " + ("PASSED" if ok else "FAILED - do not trust the results"))
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--tasks")
    ap.add_argument("--model", default="qwen3:4b-instruct")
    ap.add_argument("--port", type=int, default=11434)
    ap.add_argument("--out", default="direct_cadquery_results.csv")
    ap.add_argument("--code-dir", default="direct_cadquery_code",
                    help="where the model's raw answers and code are saved")
    ap.add_argument("--limit", type=int, default=None, help="only the first N tasks")
    ap.add_argument("--timeout", type=int, default=60, help="seconds per code run")
    ap.add_argument("--llm-timeout", type=int, default=900)
    ap.add_argument("--num-predict", type=int, default=8000,
                    help="max tokens the model may write per task (the first run used 3000, "
                         "which cut off 8 of 46 answers)")
    ap.add_argument("--reuse-raw", action="store_true",
                    help="reuse saved answers in --code-dir that are complete; only ask the model "
                         "again for missing or cut-off answers")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.tasks:
        ap.error("--tasks is required (or use --selftest)")

    problem = preflight()
    if problem:
        print("Stopped: CadQuery is not available in this Python:", problem)
        print("Use the project's venv: <project>/venv/bin/python stats/run_direct_cadquery.py ...")
        return 1
    data = json.load(open(a.tasks, encoding="utf-8"))["tasks"]
    tasks = [t for t in data if t["board_id"] == "raspberry_pi_4"
             and not t["expected"]["needs_clarification"]]
    if a.limit:
        tasks = tasks[:a.limit]
    os.makedirs(a.code_dir, exist_ok=True)
    print("%d standard Pi 4 tasks, model %s, port %d" % (len(tasks), a.model, a.port))

    rows = []
    for i, t in enumerate(tasks, 1):
        tid = t["task_id"]
        req = t["request"]["request_text"]
        row = {"task_id": tid, "category": t["category"], "request": req,
               "llm_error": "", "code_found": False, "error": ""}
        t0 = time.time()
        raw_path = os.path.join(a.code_dir, tid + ".raw.txt")
        raw = None
        if a.reuse_raw and os.path.isfile(raw_path):
            old = open(raw_path, encoding="utf-8").read()
            if old.strip() and old.count("```") % 2 == 0:
                raw = old
                row["llm_error"] = ""
        if raw is None:
            try:
                raw = ask_ollama(PROMPT.format(request=req), a.model, a.port,
                                 a.llm_timeout, a.num_predict)
            except (urllib.error.URLError, TimeoutError, OSError, KeyError, ValueError) as e:
                raw = ""
                row["llm_error"] = (type(e).__name__ + ": " + str(e))[:200]
            with open(raw_path, "w", encoding="utf-8") as f:
                f.write(raw)
        row["truncated"] = raw.count("```") % 2 == 1
        code = extract_code(raw)
        row["code_found"] = bool(code)
        if code:
            with open(os.path.join(a.code_dir, tid + ".py"), "w", encoding="utf-8") as f:
                f.write(code)
            with tempfile.TemporaryDirectory() as d:
                m = evaluate(code, d, "generated", a.timeout)
        else:
            m = {"runs": False, "error": row["llm_error"] or "no code block in answer"}
        row.update(judge(m))
        row["error"] = m.get("error", "")
        row["n_solids"] = m.get("n_solids", "")
        row["bbox"] = json.dumps(m["bbox"]) if "bbox" in m else ""
        row["seconds"] = round(time.time() - t0, 1)
        rows.append(row)
        print("[%2d/%d] %s runs=%s fits=%s %s" % (
            i, len(tasks), tid, row["runs"], row["fits"], row["error"][:60]))

    cols = ["task_id", "category", "request", "code_found", "runs", "solid_valid",
            "collision_mm3", "contains_board", "fits", "claims_done",
            "silent_failure", "truncated", "n_solids", "bbox", "seconds", "llm_error", "error"]
    with open(a.out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)

    n = len(rows)
    print("\nSummary (%d tasks, direct CadQuery, board-envelope check only)" % n)
    print("  code runs        :", fmt(sum(r["runs"] for r in rows), n))
    print("  board fits       :", fmt(sum(r["fits"] for r in rows), n))
    print("  silent failures  :", fmt(sum(r["silent_failure"] for r in rows), n),
          "(always claims done, but does not fit)")
    print("  answers cut off  :", sum(bool(r["truncated"]) for r in rows),
          "(model hit the token limit before finishing)")
    print("Results written to", a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
