# Verification report: enclosure.step

**Verdict: fail**

Board placed by screw-hole pattern, rotated 0°, translation [-42.5, -28.0, -6.8] mm. Runtime 3.4 s.

| Level | Check | Finding |
| --- | --- | --- |
| fail | Collision | Board overlaps the enclosure by 230.322109 mm³ (Ethernet, USB 2.0 / 3.0 (lower pair), USB 2.0 / 3.0 (upper pair), audio jack, board part). |
| fail | Connector access | Ethernet is blocked (409.64 mm³ in the way). |
| fail | Connector access | USB 2.0 / 3.0 (lower pair) is blocked (410.8 mm³ in the way). |
| fail | Connector access | USB 2.0 / 3.0 (upper pair) is blocked (410.8 mm³ in the way). |
| fail | Connector access | USB-C power is blocked (51.0 mm³ in the way). |
| fail | Connector access | micro-HDMI 0 is blocked (35.84 mm³ in the way). |
| fail | Connector access | micro-HDMI 1 is blocked (35.84 mm³ in the way). |
| fail | Connector access | audio jack is blocked (67.28 mm³ in the way). |
| warn | Overhangs | 61.8 mm² of downward-facing surface needs bridging or supports when printed upright. |

## Measurements

- Collision volume: 230.322109 mm³
- Mounting holes: max deviation 0.0 mm
- Connectors: Ethernet BLOCKED, USB 2.0 / 3.0 (lower pair) BLOCKED, USB 2.0 / 3.0 (upper pair) BLOCKED, USB-C power BLOCKED, micro-HDMI 0 BLOCKED, micro-HDMI 1 BLOCKED, audio jack BLOCKED
- Thinnest wall 2.0 mm (side 2.0, floor 2.0); whole walls 2.0 mm, local thinning None mm at 0 of 288 samples
- Board-to-wall clearance: {'x-': 1.0, 'x+': 1.0, 'y-': 1.0, 'y+': 1.0} mm
- Size [100.0, 63.0, 23.6] mm, overhang area 61.8 mm²
- Lid: collision-free True, screw holes aligned True

## Not checked

- Physical print: printer calibration, slicer settings and print orientation change real tolerances.
- Screw threads, screw length and tightening torque.
- Whether a real plug fits around the connector (only the connector face is checked).
- Heat, airflow, cables inside the case.
- Board placement assumes the case stands upright and the board lies flat on its supports.
