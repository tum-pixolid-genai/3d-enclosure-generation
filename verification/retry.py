"""Retry loop: generate a case, verify it independently, repair the parameters the findings
point to, and try again.

Usage (from the repository root):
    python -m verification.retry --board raspberry-pi-4.step

Each attempt records two verdicts that should not be confused:
- generator self-check: the checks the pipeline itself uses to set `assembly_validated`
  (collision with the board at its planned position, lid collision, lid screw holes, hole
  parameters, valid CAD). This is what the generator "claims".
- independent verification: verification/verify_enclosure.py, which places the board itself and
  also checks connector access and printability.
A self-check pass with a verification fail is a false success.

The repairs are fixed rules, not a language model: each failed check maps to one parameter
change. That makes the loop a non-AI baseline; an LLM repair step can replace `repair()` later.
"""

import argparse
import csv
import json
import random
import shutil
from copy import deepcopy
from pathlib import Path

import cadquery as cq

from geometry.assembly_verification import (
    align_board_to_enclosure,
    check_lid_collision,
    check_mounting_alignment,
    detect_collision,
    get_assembly_configuration,
    load_board_step,
    validate_cad_geometry,
    verify_lid_fasteners,
)
from verification.failure_cases import build_case, make_dims
from verification.verify_enclosure import _jsonable, verify

HERE = Path(__file__).resolve().parent
RUNS = HERE / "retry_runs"
RESULTS = HERE / "results"
MAX_ATTEMPTS = 4

BOARD_W, BOARD_L = 85.0, 56.0
TARGET_CLEARANCE_MM = 1.0   # per side, Pixolid's empirical reference
DEFAULT_WALL_MM = 2.0


def default_params():
    data, dims, mounting = get_assembly_configuration()
    return {
        "inner_width_mm": dims["inner_width_mm"],
        "inner_length_mm": dims["inner_length_mm"],
        "inner_height_mm": dims["inner_height_mm"],
        "wall_mm": DEFAULT_WALL_MM,
        "mounting": mounting,
        "openings": True,
        "opening_reach_mm": 0.6,      # also open connectors that stop within this of the wall
        "open_thin_bridges": True,
        "lid_config": None,
        "openings_planned_for_default_cavity": False,
    }


def build(board, p):
    dims = make_dims(p["inner_width_mm"], p["inner_length_mm"], p["inner_height_mm"], p["wall_mm"])
    _, default_dims, _ = get_assembly_configuration()
    enclosure, lid = build_case(
        board, dims, p["wall_mm"], p["mounting"],
        detect_reach_mm=p["opening_reach_mm"], openings=p["openings"],
        open_thin_bridges=p["open_thin_bridges"], lid_config=p["lid_config"],
        opening_dims=default_dims if p["openings_planned_for_default_cavity"] else None)
    return enclosure, lid, dims


def self_check(board, enclosure, lid, dims, p):
    """The pipeline's own checks: board at its planned position, not placed by measurement."""
    data, _, _ = get_assembly_configuration()
    aligned = align_board_to_enclosure(board, dims, p["wall_mm"], 3.0,
                                       pcb_origin_x=BOARD_W / 2, pcb_origin_y=BOARD_L / 2)
    collision = detect_collision(enclosure, aligned)
    lid_collision = check_lid_collision(lid, enclosure, aligned)
    fasteners = verify_lid_fasteners(enclosure, lid, dims)
    geometry = validate_cad_geometry(enclosure)
    holes_ok = (check_mounting_alignment(data, p["mounting"])["parameter_alignment_passed"]
                if p["mounting"] else True)
    checks = {"collision_free": not collision["collision_detected"],
              "lid_collision_free": lid_collision["collision_free"],
              "lid_fasteners_valid": fasteners["valid"],
              "geometry_valid": geometry["geometry_valid"],
              "hole_parameters_consistent": holes_ok}
    return all(checks.values()), checks


def repair(report, p):
    """Map each failed check to one parameter change. Returns (new_params, actions)."""
    failed = {f["check"] for f in report["findings"] if f["level"] == "fail"}
    texts = [f["text"] for f in report["findings"] if f["level"] == "fail"]
    q = deepcopy(p)
    actions = []
    _, default_dims, default_mounting = get_assembly_configuration()

    if "Wall thickness" in failed and q["wall_mm"] < DEFAULT_WALL_MM:
        q["wall_mm"] = DEFAULT_WALL_MM
        actions.append(f"walls {p['wall_mm']} -> {DEFAULT_WALL_MM} mm")
    if "Mounting holes" in failed or ("Collision" in failed and q["mounting"] is None):
        if q["mounting"] is None:
            q["mounting"] = default_mounting
            actions.append("add standoffs under the board")
        elif q["mounting"] != default_mounting:
            q["mounting"] = default_mounting
            actions.append("move standoffs to the board's hole pattern")
    need_w = BOARD_W + 2 * TARGET_CLEARANCE_MM
    need_l = BOARD_L + 2 * TARGET_CLEARANCE_MM
    if ({"Clearance", "Collision"} & failed) and (q["inner_width_mm"] < need_w
                                                 or q["inner_length_mm"] < need_l):
        q["inner_width_mm"] = max(q["inner_width_mm"], need_w)
        q["inner_length_mm"] = max(q["inner_length_mm"], need_l)
        q["openings_planned_for_default_cavity"] = False
        actions.append(f"cavity -> {q['inner_width_mm']} x {q['inner_length_mm']} mm "
                       f"({TARGET_CLEARANCE_MM} mm per side)")
    if "Lid" in failed:
        q["inner_height_mm"] = round(q["inner_height_mm"] + 2.0, 3)
        actions.append(f"cavity height +2 mm -> {q['inner_height_mm']} mm")
    if "Lid screws" in failed and q["lid_config"] is not None:
        q["lid_config"] = None
        actions.append("lid screw holes back onto the case bosses")
    if "Thin bridge" in failed and not q["open_thin_bridges"]:
        q["open_thin_bridges"] = True
        actions.append("open thin bridges above openings up to the top edge")
    if "Connector access" in failed:
        if not q["openings"]:
            q["openings"] = True
            actions.append("cut connector openings")
        elif not actions and q["opening_reach_mm"] < 1.2:
            # Only widen the search when nothing else explains the blocked connector.
            q["opening_reach_mm"] = round(q["opening_reach_mm"] + 0.6, 3)
            actions.append(f"open connectors up to {q['opening_reach_mm']} mm from the wall")
        elif not actions and (q["inner_width_mm"] < default_dims["inner_width_mm"]
                              or q["inner_length_mm"] < default_dims["inner_length_mm"]):
            # Wider openings did not help. In a short case the lid screw bosses, which sit
            # outside the corners, end up in front of the USB and Ethernet openings.
            q["inner_width_mm"] = max(q["inner_width_mm"], default_dims["inner_width_mm"])
            q["inner_length_mm"] = max(q["inner_length_mm"], default_dims["inner_length_mm"])
            actions.append(f"cavity -> {q['inner_width_mm']} x {q['inner_length_mm']} mm "
                           "so the lid screw bosses clear the connector openings")
    if not actions:
        return None, [f"no repair rule for: {'; '.join(texts)}"]
    return q, actions


def run(name, start, board, board_path, max_attempts=MAX_ATTEMPTS):
    folder = RUNS / name
    if folder.exists():
        shutil.rmtree(folder)
    params, history = start, []
    for attempt in range(1, max_attempts + 1):
        try:
            enclosure, lid, dims = build(board, params)
        except Exception as error:  # some random parameter sets cannot be built at all
            history.append({"attempt": attempt, "verification_verdict": "fail",
                            "failed_checks": ["Build"], "generator_self_check_passed": False,
                            "false_success": False, "build_error": str(error)})
            print(f"  attempt {attempt}: build failed: {error}", flush=True)
            break
        claim, claim_checks = self_check(board, enclosure, lid, dims, params)
        out = folder / f"attempt_{attempt}"
        out.mkdir(parents=True, exist_ok=True)
        cq.exporters.export(enclosure, str(out / "enclosure.step"))
        cq.exporters.export(lid, str(out / "lid.step"))
        report = verify(out / "enclosure.step", board_path, out / "lid.step")
        (out / "report.json").write_text(json.dumps(report, indent=2, default=_jsonable), encoding="utf-8")
        failed = sorted({f["check"] for f in report["findings"] if f["level"] == "fail"})
        entry = {"attempt": attempt,
                 "parameters": {k: v for k, v in params.items() if k != "mounting"}
                 | {"standoffs": "none" if params["mounting"] is None else
                    f"{params['mounting']['spacing_x_mm']} x {params['mounting']['spacing_y_mm']} mm"},
                 "generator_self_check_passed": claim,
                 "generator_self_check": claim_checks,
                 "verification_verdict": report["verdict"],
                 "failed_checks": failed,
                 "false_success": claim and report["verdict"] == "fail"}
        history.append(entry)
        print(f"  attempt {attempt}: self-check {'pass' if claim else 'fail'}, "
              f"verification {report['verdict']} {failed or ''}", flush=True)
        if report["verdict"] != "fail":
            break
        params, actions = repair(report, params)
        entry["repairs_for_next_attempt"] = actions
        print(f"    repair: {'; '.join(actions)}", flush=True)
        if params is None:
            break
    return {"scenario": name, "attempts": len(history),
            "first_attempt_verdict": history[0]["verification_verdict"],
            "final_verdict": history[-1]["verification_verdict"],
            "history": history}


SCENARIOS = [
    ("S0_pipeline_defaults", "pipeline settings: openings only where the board hits the wall",
     {"opening_reach_mm": 0.0}),
    ("S1_no_openings", "no connector openings", {"openings": False}),
    ("S2_cavity_too_small", "cavity 84 x 55 mm",
     {"inner_width_mm": 84.0, "inner_length_mm": 55.0, "openings_planned_for_default_cavity": True}),
    ("S3_standoffs_shifted", "standoffs 2 mm off", {"mounting_shift_mm": 2.0}),
    ("S4_walls_too_thin", "0.6 mm walls", {"wall_mm": 0.6}),
    ("S5_thin_bridge", "USB openings leave 0.5 mm at the top", {"open_thin_bridges": False}),
    ("S6_lid_holes_off", "lid holes 1.5 mm off", {"lid_config": {"side_offset_mm": 0.5}}),
    ("S7_no_standoffs", "no standoffs", {"mounting": None}),
    ("S8_case_too_low", "cavity 2 mm lower", {"inner_height_mm": 19.6}),
]


def random_scenarios(n, seed):
    """Random starting parameters. The repair rules were not tuned to any of them."""
    rng = random.Random(seed)
    out = []
    for i in range(n):
        change = {
            "inner_width_mm": round(BOARD_W + 2 * rng.uniform(-1.5, 2.0), 1),
            "inner_length_mm": round(BOARD_L + 2 * rng.uniform(-1.5, 2.0), 1),
            "inner_height_mm": round(rng.uniform(18.5, 24.0), 1),
            "wall_mm": rng.choice([0.6, 1.0, 1.5, 2.0, 2.5]),
            "opening_reach_mm": rng.choice([0.0, 0.6]),
            "open_thin_bridges": rng.choice([True, False]),
            "lid_config": rng.choice([None, None, {"side_offset_mm": 0.5}, {"side_offset_mm": 1.0}]),
        }
        shift = rng.choice([0.0, 0.0, 0.0, 1.0, 2.5, None])
        if shift is None:
            change["mounting"] = None
        elif shift:
            change["mounting_shift_mm"] = shift
        desc = (f"cavity {change['inner_width_mm']} x {change['inner_length_mm']} x {change['inner_height_mm']}, "
                f"wall {change['wall_mm']}, reach {change['opening_reach_mm']}, "
                f"bridge fix {'on' if change['open_thin_bridges'] else 'off'}, "
                f"lid offset {change['lid_config']['side_offset_mm'] if change['lid_config'] else 'none'}, "
                f"standoffs {'none' if shift is None else f'shift {shift}'}")
        out.append((f"R{i + 1:02d}", desc, change))
    return out


def summarise(results, title, path_stem):
    n = len(results)
    first_pass = sum(r["first_attempt_verdict"] != "fail" for r in results)
    final_pass = sum(r["final_verdict"] != "fail" for r in results)
    false_first = sum(r["history"][0]["false_success"] for r in results)
    attempts_all = [h for r in results for h in r["history"]]
    false_all = sum(h["false_success"] for h in attempts_all)
    claimed = sum(h["generator_self_check_passed"] for h in attempts_all)
    rows = []
    for r in results:
        h0 = r["history"][0]
        repairs = " → ".join("; ".join(h.get("repairs_for_next_attempt", [])) for h in r["history"]
                             if h.get("repairs_for_next_attempt"))
        rows.append({"scenario": r["scenario"], "start": r["description"],
                     "first attempt": h0["verification_verdict"] + (f" ({', '.join(h0['failed_checks'])})"
                                                                   if h0["failed_checks"] else ""),
                     "self-check on first attempt": "pass" if h0["generator_self_check_passed"] else "fail",
                     "false success": "yes" if h0["false_success"] else "no",
                     "repairs": repairs or "-", "attempts": r["attempts"],
                     "final": r["final_verdict"] + (f" ({', '.join(r['history'][-1]['failed_checks'])})"
                                                   if r["final_verdict"] == "fail" else "")})
    (RESULTS / f"{path_stem}.json").write_text(json.dumps(results, indent=2, default=_jsonable), encoding="utf-8")
    with open(RESULTS / f"{path_stem}.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    cols = list(rows[0])
    md = [f"# {title}", "",
          f"- Scenarios: {n}. Passing on the first attempt: {first_pass}/{n}. "
          f"Passing after retry: {final_pass}/{n}.",
          f"- Average attempts: {sum(r['attempts'] for r in results) / n:.2f} (maximum {MAX_ATTEMPTS}).",
          f"- False successes (generator self-check passed, independent verification failed): "
          f"{false_first} of {n} first attempts; {false_all} of the {claimed} attempts the self-check passed.",
          "", "| " + " | ".join(cols) + " |", "| " + " | ".join("---" for _ in cols) + " |"]
    md += ["| " + " | ".join(str(r[c]) for c in cols) + " |" for r in rows]
    (RESULTS / f"{path_stem}.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md[:5]))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--board", required=True, help="Raspberry Pi 4 STEP file")
    parser.add_argument("--random", type=int, default=30, help="number of random scenarios (0 = none)")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--random-only", action="store_true", help="skip the nine fixed scenarios")
    args = parser.parse_args()
    board = load_board_step(args.board)
    RESULTS.mkdir(parents=True, exist_ok=True)

    for title, stem, scenarios in (
        ("Retry results: one injected defect each", "retry_results",
         [] if args.random_only else SCENARIOS),
        (f"Retry results: {args.random} random parameter sets (seed {args.seed})",
         f"retry_random_seed{args.seed}",
         random_scenarios(args.random, args.seed) if args.random else []),
    ):
        if not scenarios:
            continue
        results = []
        for name, description, change in scenarios:
            print(f"{name}: {description}", flush=True)
            start = default_params()
            change = dict(change)
            if "mounting_shift_mm" in change:
                start["mounting"] = {**start["mounting"], "spacing_x_mm":
                                     start["mounting"]["spacing_x_mm"] + change.pop("mounting_shift_mm")}
            start.update(change)
            result = run(name, start, board, args.board)
            result["description"] = description
            results.append(result)
        summarise(results, title, stem)


if __name__ == "__main__":
    main()
