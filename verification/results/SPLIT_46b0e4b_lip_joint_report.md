# Verification report: lower.step + upper.step

**Verdict: fail**

Board placed by screw-hole pattern, rotated 0°, translation [-44.0, -26.75, -6.3] mm. Runtime 4.8 s.

| Level | Check | Finding |
| --- | --- | --- |
| fail | Local thinning | Wall is locally 0.65 mm thin (thinnest: one height only, lower, at 40° from the board centre, z = -1.72 mm). Thin samples below 1.2 mm: 63 one height only, 7 opening edge, of 465. Whole walls are 2.0 mm. Below 0.8 mm (2 extrusion lines) such a feature breaks easily. |
| warn | Overhangs | 15.1 mm² of downward-facing surface needs bridging or supports when printed upright. |

## Measurements

- Collision volume: 0 mm³
- Mounting holes: max deviation 0.0 mm
- Connectors: Ethernet open, USB 2.0 / 3.0 (lower pair) open, USB 2.0 / 3.0 (upper pair) open, USB-C power open, micro-HDMI 0 open, micro-HDMI 1 open, audio jack open
- Thinnest wall 0.65 mm (side 0.65, floor 2.0); whole walls 2.0 mm, local thinning 0.65 mm at 70 of 465 samples
- Board-to-wall clearance: {'x-': 1.0, 'x+': 4.0, 'y-': 3.5, 'y+': 1.0} mm
- Size [94.0, 64.5, 26.6] mm, overhang area 15.1 mm²
- Split case: halves overlap 0 mm³; overhang by part {'lower': 8.6, 'upper': 6.5} mm² (upper half measured upside down)

## Not checked

- Physical print: printer calibration, slicer settings and print orientation change real tolerances.
- Screw threads, screw length and tightening torque.
- Whether a real plug fits around the connector (only the connector face is checked).
- Heat, airflow, cables inside the case.
- Board placement assumes the case stands upright and the board lies flat on its supports.
- Split case: whether the snap fit or lip actually holds and comes apart again (only the geometry of the two halves is checked, not the strength of the joint).
