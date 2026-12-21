# Verification report: enclosure.step

**Verdict: fail**

Board placed by centred (no screw-hole pattern found), rotated 0°, translation [-42.5, -28.0, -9.8] mm. Runtime 4.1 s.

| Level | Check | Finding |
| --- | --- | --- |
| warn | Placement | No screw-hole pattern found; the board was centred in the case. |
| fail | Collision | Board overlaps the enclosure by 155.939989 mm³ (Ethernet, USB 2.0 / 3.0 (lower pair), USB 2.0 / 3.0 (upper pair), USB-C power, audio jack, board part). |
| fail | Mounting holes | Board holes are up to 28.853 mm off the enclosure holes. |
| fail | Connector access | Ethernet is blocked (73.92 mm³ in the way). |
| fail | Connector access | USB 2.0 / 3.0 (lower pair) is blocked (62.4 mm³ in the way). |
| fail | Connector access | USB 2.0 / 3.0 (upper pair) is blocked (62.4 mm³ in the way). |
| fail | Connector access | USB-C power is blocked (40.8 mm³ in the way). |
| fail | Connector access | micro-HDMI 0 is blocked (30.72 mm³ in the way). |
| fail | Connector access | micro-HDMI 1 is blocked (30.72 mm³ in the way). |
| fail | Connector access | audio jack is blocked (27.84 mm³ in the way). |
| warn | Overhangs | 158.8 mm² of downward-facing surface needs bridging or supports when printed upright. |

## Measurements

- Collision volume: 155.939989 mm³
- Mounting holes: max deviation 28.853 mm
- Connectors: Ethernet BLOCKED, USB 2.0 / 3.0 (lower pair) BLOCKED, USB 2.0 / 3.0 (upper pair) BLOCKED, USB-C power BLOCKED, micro-HDMI 0 BLOCKED, micro-HDMI 1 BLOCKED, audio jack BLOCKED
- Thinnest wall 2.0 mm (side 2.0, floor 2.0); whole walls 2.0 mm, local thinning None mm at 0 of 231 samples
- Board-to-wall clearance: {'x-': 1.0, 'x+': 1.0, 'y-': 1.0, 'y+': 1.0} mm
- Size [100.0, 63.0, 23.6] mm, overhang area 158.8 mm²
- Lid: collision-free True, screw holes aligned True

## Not checked

- Physical print: printer calibration, slicer settings and print orientation change real tolerances.
- Screw threads, screw length and tightening torque.
- Whether a real plug fits around the connector (only the connector face is checked).
- Heat, airflow, cables inside the case.
- Board placement assumes the case stands upright and the board lies flat on its supports.
