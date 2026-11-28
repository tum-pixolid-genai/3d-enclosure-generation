# Verification report: enclosure.step

**Verdict: fail**

Board placed by screw-hole pattern, rotated 0°, translation [-42.5, -28.0, -7.5] mm. Runtime 1.8 s.

| Level | Check | Finding |
| --- | --- | --- |
| fail | Collision | Board overlaps the enclosure by 1.076577 mm³ (Ethernet, USB 2.0 / 3.0 (lower pair)). |
| fail | Connector access | Ethernet is blocked (0.846 mm³ in the way). |
| fail | Connector access | USB 2.0 / 3.0 (lower pair) is blocked (2.87 mm³ in the way). |
| fail | Wall thickness | Thinnest wall is 0.6 mm (minimum 0.8 mm). |
| warn | Overhangs | 90.9 mm² of downward-facing surface needs bridging or supports when printed upright. |

## Measurements

- Collision volume: 1.076577 mm³
- Mounting holes: max deviation 0.0 mm
- Connectors: Ethernet BLOCKED, USB 2.0 / 3.0 (lower pair) BLOCKED, USB 2.0 / 3.0 (upper pair) open, USB-C power open, micro-HDMI 0 open, micro-HDMI 1 open, audio jack open
- Thinnest wall 0.6 mm (side 0.6, floor 0.6)
- Board-to-wall clearance: {'x-': 1.0, 'x+': 1.0, 'y-': 1.0, 'y+': 1.0} mm
- Size [97.2, 60.2, 22.2] mm, overhang area 90.9 mm²
- Lid: collision-free True, screw holes aligned True

## Not checked

- Physical print: printer calibration, slicer settings and print orientation change real tolerances.
- Screw threads, screw length and tightening torque.
- Whether a real plug fits around the connector (only the connector face is checked).
- Heat, airflow, cables inside the case.
- Board placement assumes the case stands upright and the board lies flat on its supports.
