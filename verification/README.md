# Verification

Checks whether a Raspberry Pi 4 fits a given enclosure and whether the enclosure can be printed.
It works on **any** enclosure file, not only the ones our pipeline generates: STEP or STL, in any
position and turned in steps of 90° around the vertical axis. This covers Pixolid's suggestion to
verify cases made with other tools.

It reuses the collision, PCB and mounting-hole helpers in `geometry/assembly_verification.py` and
does not change any file in `geometry/`.

## Run

From the repository root, in the project's virtual environment:

```
pip install trimesh rtree        # once, in addition to the backend requirements

# one enclosure (lid optional; it must be in the same coordinates as the enclosure)
python -m verification.verify_enclosure path/to/enclosure.step --lid path/to/lid.step \
    --board ../pixolid-demo-outputs/reference-models/raspberry-pi-4.step --out verification_results

# all test cases: builds the models in verification/cases/, writes verification/results/
python -m verification.failure_cases --board ../pixolid-demo-outputs/reference-models/raspberry-pi-4.step
# optional: also check a case made by the current pipeline
#   --pipeline-case <.../enclosure_candidate_cutouts.step> --pipeline-lid <.../enclosure_lid.step>
```

The board file is the Raspberry Pi 4 reference STEP (Innerscene, CC0; see the backend README).
Each run writes a JSON report and a short Markdown report. A STEP case takes about 2 s; an STL case
about 30 to 40 s, because the mesh has to be turned into a solid first.

## What is checked

| Check | How | Fails when |
| --- | --- | --- |
| Placement | Board holes are matched to vertical screw holes in the case (any 90° turn); the board is lowered onto whatever is under it. Without a hole pattern (STL) the board is centred. | The board can only sit on a wall, or nothing is under it |
| Collision | Overlap volume between board and case | > 0.01 mm³ |
| Mounting holes | Board hole centres vs. case hole centres | > 0.3 mm apart |
| Connector access | A box the size of each connector face is extended outwards from the PCB edge; case or lid material in it blocks the plug | Any material in the way |
| Lid | Lid vs. board and case; lid screw holes vs. case holes | Overlap, or holes > 0.3 mm apart |
| Wall thickness | Rays through side walls and floor, measured perpendicular to the wall | < 1.2 mm, the generator's own minimum `MIN_WALL_THICKNESS_MM` (warning < 1.6 mm) |
| Board-to-wall clearance | Rays from the PCB edges to the inner wall | < 0.3 mm (warning < 1.0 mm, Pixolid's empirical reference) |
| Thin bridges | Material left above each connector opening | < 1.2 mm |
| Printable body | Mesh is closed and in one piece | Not watertight or several bodies |
| Build volume | Part size vs. printer | Larger than 220 × 220 × 250 mm |
| Overhangs | Downward faces off the bed when printed upright | Warning only |

The limits are in `RULES` at the top of `verify_enclosure.py`. They are common FDM guidelines for a
0.4 mm nozzle, not standards, and should be tuned to the printer that is actually used.

## Results (2026-11-28, rerun 2026-12-17)

Each broken case changes one thing in the correct reference case. Full table:
`results/failure_cases.md`; one report per case in `results/`.

| Case | Result |
| --- | --- |
| G0 reference case | pass (overhang warning only) |
| F1–F8: no openings, cavity too small, standoffs shifted, walls too thin, thin bridge, lid holes off, no standoffs, case too low | all 8 fail, each with the expected check |
| E1 reference case as STL | pass; holes cannot be checked from a mesh (warning) |
| E2 case modelled with other code, rotated 90° and moved | pass; placement found exactly the 90° turn and the offset used to build it |
| E3 the same case as STL | pass; board centred instead of matched by holes (warning) |
| P0 current pipeline output | **fail: the two micro-HDMI ports are blocked** (see below) |

**Finding in the current pipeline output.** The generated Pi 4 case is collision-free but has no
openings for the two micro-HDMI ports. Their connectors end exactly at the inner wall
(y = −29.0 mm), and the cut-out step only opens the wall where the board reaches into it. A
collision check alone cannot see this; the connector-access check can. The reference case G0 fixes
it by also opening connectors that come within 0.6 mm of the wall.

Two side effects showed up in F2 and F4: when the case gets narrower, the lid screw bosses move
inwards and cut into the USB and Ethernet openings. They are reported as collisions.

## Retry

`retry.py` closes the loop: generate a case, verify it, change the parameters the failed checks
point to, and try again (at most 4 attempts). Every attempt records two verdicts:

- **Generator self-check**: the checks the pipeline itself uses to set `assembly_validated`
  (collision with the board at its planned position, lid collision, lid screw holes, hole
  parameters, valid CAD). This is what the generator claims.
- **Independent verification**: `verify_enclosure.py`, which places the board itself and also
  checks connector access and printability.

A self-check pass with a verification fail is a **false success**.

```
python -m verification.retry --board ../pixolid-demo-outputs/reference-models/raspberry-pi-4.step
# 9 fixed scenarios + 30 random parameter sets; --seed N picks another random set,
# --random-only skips the fixed scenarios
```

The repairs are fixed rules, one parameter change per failed check, so this is a non-AI baseline.
An LLM repair step can replace `repair()` later.

| Failed check | Repair |
| --- | --- |
| Wall thickness | walls back to 2.0 mm |
| Mounting holes, or collision without standoffs | standoffs on the board's hole pattern |
| Clearance or collision in a small cavity | cavity = board + 1 mm per side |
| Lid collision | cavity 2 mm higher |
| Lid screws | lid holes back onto the case bosses |
| Thin bridge | open the wall above the opening to the top edge |
| Connector access | cut openings; then also open connectors up to 0.6 / 1.2 mm from the wall; then enlarge a short cavity so the lid screw bosses clear the openings |

### Results (2026-11-28, rerun 2026-12-17)

| Set | Pass on 1st attempt | Pass after retry | Avg. attempts | False successes |
| --- | --- | --- | --- | --- |
| 9 scenarios, one injected defect each | 0/9 | 9/9 | 2.00 | 3 of 9 first attempts |
| 30 random sets, seed 7 (development) | 0/30 | 30/30 | 2.80 | 1 of 30 first attempts |
| **30 random sets, seed 11 (held out)** | **0/30** | **29/30** | **2.63** | **3 of 30 first attempts** |

How to read this:

- The nine fixed scenarios mirror the failure cases, and the rules were written with them in mind,
  so 9/9 shows that the loop works, not how well it generalises.
- On seed 7 the first rules repaired 25/30. Two rules were added after looking at the five misses
  (enlarge a short cavity when the lid screw bosses block the openings; measure clearance also
  below the PCB, where a slot cut for the PCB cannot hide a too-small cavity). Seed 11 was run
  afterwards without any change, so it is the fair number: 29/30. The one miss (R08) ran out of
  attempts: it started with several defects, and the loop fixes them one round at a time.
- On seed 11 the generator self-check passed 49 attempts; the independent verification failed 20
  of them (41 %). The self-check cannot see blocked connectors, thin bridges, thin walls, a board
  without standoffs or a missing clearance. Three first attempts were false successes, among them
  the current pipeline settings (scenario S0: micro-HDMI blocked).
- All scenarios are generated here. They test the loop, not the agent's real outputs; running the
  loop on the agent's designs is the next step.
- 2026-12-17: the wall rule was raised from 0.8 mm to the generator's own 1.2 mm minimum. All
  counts above stayed the same, but under the old rule 9 final designs (seed 7: R02, R15, R20;
  seed 11: R10, R11, R12, R16, R22, R25) passed with 1.0 mm walls. They are now repaired to 2.0 mm.
  The failure cases are unchanged: all 8 defects are still caught.

Files: `results/retry_results.*`, `results/retry_random_seed7.*`, `results/retry_random_seed11.*`
(`.json` holds every attempt with its parameters, self-check, verdict and repairs).

## Not checked

- Physical fit: printer calibration, slicer settings and print orientation change real tolerances.
  The 1 mm clearance is an empirical reference that still needs a print test.
- Screw threads, screw length, torque; whether a real plug fits around the connector housing.
- Heat, airflow, cables.
- Cases lying on their side, boards mounted upside down or at angles other than 90° steps.
- Boards other than the Raspberry Pi 4 (the connector names are for the Pi 4 reference STEP; the
  rest only needs the board's STEP and hole positions in `geometry/board_data.py`).
- Real third-party files: E2 and E3 were modelled here with different code to stand in for them.
  A downloaded case (CC0 or CC-BY only, recorded in the `shape_register.csv` of the blind-test
  protocol) is the next test.
