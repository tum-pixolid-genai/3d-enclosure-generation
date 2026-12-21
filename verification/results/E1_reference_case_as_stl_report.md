# Verification report: enclosure.stl

**Verdict: pass with warnings**

Board placed by centred (no screw-hole pattern found), rotated 0°, translation [-42.5, -28.0, -6.8] mm. Runtime 44.3 s.

| Level | Check | Finding |
| --- | --- | --- |
| warn | Placement | No screw-hole pattern found; the board was centred in the case. |
| warn | Mounting holes | STL meshes carry no hole geometry, so screw holes cannot be matched. |
| warn | Lid screws | STL lid: screw holes cannot be matched. |
| warn | Overhangs | 158.9 mm² of downward-facing surface needs bridging or supports when printed upright. |

## Measurements

- Collision volume: 0 mm³
- Mounting holes: not verifiable
- Connectors: Ethernet open, USB 2.0 / 3.0 (lower pair) open, USB 2.0 / 3.0 (upper pair) open, USB-C power open, micro-HDMI 0 open, micro-HDMI 1 open, audio jack open
- Thinnest wall 2.0 mm (side 2.0, floor 2.0); whole walls 2.0 mm, local thinning None mm at 0 of 231 samples
- Board-to-wall clearance: {'x-': 1.0, 'x+': 1.0, 'y-': 1.0, 'y+': 1.0} mm
- Size [100.0, 63.0, 23.6] mm, overhang area 158.9 mm²
- Lid: collision-free True, screw holes aligned None

## Not checked

- Physical print: printer calibration, slicer settings and print orientation change real tolerances.
- Screw threads, screw length and tightening torque.
- Whether a real plug fits around the connector (only the connector face is checked).
- Heat, airflow, cables inside the case.
- Board placement assumes the case stands upright and the board lies flat on its supports.
