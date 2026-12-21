# Verification report: enclosure.stl

**Verdict: pass with warnings**

Board placed by centred (no screw-hole pattern found), rotated 90°, translation [119.0, 35.0, 10.0] mm. Runtime 40.8 s.

| Level | Check | Finding |
| --- | --- | --- |
| warn | Placement | No screw-hole pattern found; the board was centred in the case. |
| warn | Mounting holes | STL meshes carry no hole geometry, so screw holes cannot be matched. |
| warn | Overhangs | 209.8 mm² of downward-facing surface needs bridging or supports when printed upright. |

## Measurements

- Collision volume: 7.3e-05 mm³
- Mounting holes: not verifiable
- Connectors: Ethernet open, USB 2.0 / 3.0 (lower pair) open, USB 2.0 / 3.0 (upper pair) open, USB-C power open, micro-HDMI 0 open, micro-HDMI 1 open, audio jack open
- Thinnest wall 2.0 mm (side 2.5, floor 2.0); whole walls 2.5 mm, local thinning None mm at 0 of 222 samples
- Board-to-wall clearance: {'x-': 1.5, 'x+': 1.5, 'y-': 2.5, 'y+': 2.5} mm
- Size [66.0, 93.0, 27.5] mm, overhang area 209.8 mm²

## Not checked

- Physical print: printer calibration, slicer settings and print orientation change real tolerances.
- Screw threads, screw length and tightening torque.
- Whether a real plug fits around the connector (only the connector face is checked).
- Heat, airflow, cables inside the case.
- Board placement assumes the case stands upright and the board lies flat on its supports.
