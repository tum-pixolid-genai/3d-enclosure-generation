# Verification report: lower.step + upper.step

**Verdict: pass with warnings**

Board placed by screw-hole pattern, rotated 0°, translation [-44.0, -26.75, -6.3] mm. Runtime 3.9 s.

| Level | Check | Finding |
| --- | --- | --- |
| warn | Local thinning | Wall is locally 1.0 mm thin (thinnest: opening edge, lower, at 10° from the board centre, z = -5.47 mm). Thin samples below 1.2 mm: 4 one height only, 7 opening edge, of 452. Whole walls are 2.0 mm. Check this spot on the print. |
| warn | Overhangs | 166.4 mm² of downward-facing surface needs bridging or supports when printed upright. |

## Measurements

- Collision volume: 0 mm³
- Mounting holes: max deviation 0.0 mm
- Connectors: Ethernet open, USB 2.0 / 3.0 (lower pair) open, USB 2.0 / 3.0 (upper pair) open, USB-C power open, micro-HDMI 0 open, micro-HDMI 1 open, audio jack open
- Thinnest wall 1.0 mm (side 1.0, floor 2.0); whole walls 2.0 mm, local thinning 1.0 mm at 11 of 452 samples
- Board-to-wall clearance: {'x-': 1.0, 'x+': 4.0, 'y-': 3.5, 'y+': 1.0} mm
- Size [97.0, 67.5, 26.6] mm, overhang area 166.4 mm²
- Split case: halves overlap 0 mm³; overhang by part {'lower': 38.4, 'upper': 128.0} mm² (upper half measured upside down)

## Not checked

- Physical print: printer calibration, slicer settings and print orientation change real tolerances.
- Screw threads, screw length and tightening torque.
- Whether a real plug fits around the connector (only the connector face is checked).
- Heat, airflow, cables inside the case.
- Board placement assumes the case stands upright and the board lies flat on its supports.
- Split case: whether the snap fit or lip actually holds and comes apart again (only the geometry of the two halves is checked, not the strength of the joint).
