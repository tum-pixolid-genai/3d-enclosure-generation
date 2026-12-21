# Verification report: enclosure.step

**Verdict: fail**

Board placed by screw-hole pattern, rotated 0°, translation [-42.5, -28.0, -6.8] mm. Runtime 2.7 s.

| Level | Check | Finding |
| --- | --- | --- |
| fail | Thin bridge | Only 0.5 mm of material above the USB 2.0 / 3.0 (lower pair) opening. |
| fail | Thin bridge | Only 0.5 mm of material above the USB 2.0 / 3.0 (upper pair) opening. |
| warn | Overhangs | 215.6 mm² of downward-facing surface needs bridging or supports when printed upright. |

## Measurements

- Collision volume: 0 mm³
- Mounting holes: max deviation 0.0 mm
- Connectors: Ethernet open, USB 2.0 / 3.0 (lower pair) open, USB 2.0 / 3.0 (upper pair) open, USB-C power open, micro-HDMI 0 open, micro-HDMI 1 open, audio jack open
- Thinnest wall 2.0 mm (side 2.0, floor 2.0); whole walls 2.0 mm, local thinning None mm at 0 of 231 samples
- Board-to-wall clearance: {'x-': 1.0, 'x+': 1.0, 'y-': 1.0, 'y+': 1.0} mm
- Size [100.0, 63.0, 23.6] mm, overhang area 215.6 mm²
- Lid: collision-free True, screw holes aligned True

## Not checked

- Physical print: printer calibration, slicer settings and print orientation change real tolerances.
- Screw threads, screw length and tightening torque.
- Whether a real plug fits around the connector (only the connector face is checked).
- Heat, airflow, cables inside the case.
- Board placement assumes the case stands upright and the board lies flat on its supports.
