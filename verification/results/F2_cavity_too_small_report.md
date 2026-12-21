# Verification report: enclosure.step

**Verdict: fail**

Board placed by screw-hole pattern, rotated 0°, translation [-42.5, -28.0, -6.8] mm. Runtime 3.2 s.

| Level | Check | Finding |
| --- | --- | --- |
| fail | Collision | Board overlaps the enclosure by 200.380869 mm³ (Ethernet, USB 2.0 / 3.0 (lower pair), board part). |
| fail | Connector access | Ethernet is blocked (1.225 mm³ in the way). |
| fail | Connector access | USB 2.0 / 3.0 (lower pair) is blocked (3.985 mm³ in the way). |
| fail | Clearance | The board edge is inside the wall: the cavity is too small. |
| warn | Overhangs | 158.8 mm² of downward-facing surface needs bridging or supports when printed upright. |

## Measurements

- Collision volume: 200.380869 mm³
- Mounting holes: max deviation 0.0 mm
- Connectors: Ethernet BLOCKED, USB 2.0 / 3.0 (lower pair) BLOCKED, USB 2.0 / 3.0 (upper pair) open, USB-C power open, micro-HDMI 0 open, micro-HDMI 1 open, audio jack open
- Thinnest wall 2.0 mm (side 2.0, floor 2.0); whole walls 2.0 mm, local thinning None mm at 0 of 236 samples
- Board-to-wall clearance: {'x-': 0.0, 'x+': 0.0, 'y-': 0.0, 'y+': 0.0} mm
- Size [97.0, 60.0, 23.6] mm, overhang area 158.8 mm²
- Lid: collision-free True, screw holes aligned True

## Not checked

- Physical print: printer calibration, slicer settings and print orientation change real tolerances.
- Screw threads, screw length and tightening torque.
- Whether a real plug fits around the connector (only the connector face is checked).
- Heat, airflow, cables inside the case.
- Board placement assumes the case stands upright and the board lies flat on its supports.
