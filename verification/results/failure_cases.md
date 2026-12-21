# Verification test cases

| id | case | injected defect | expected | verdict | failed checks | as expected | placement | runtime s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| G0 | Reference case | none: every connector opened, lid with 4 screws | pass | pass with warnings | - | yes | screw-hole pattern, 0° | 2.8 |
| P0 | Current pipeline output | openings only where the board hits the wall | unknown | fail | Connector access | n/a | screw-hole pattern, 0° | 2.6 |
| F1 | No openings | no connector openings at all | fail (Connector access) | fail | Collision; Connector access | yes | screw-hole pattern, 0° | 3.4 |
| F2 | Cavity too small | inner cavity 3 mm shorter and narrower than the board needs | fail (Collision) | fail | Clearance; Collision; Connector access | yes | screw-hole pattern, 0° | 3.2 |
| F3 | Standoffs shifted | two standoffs 2 mm off the Pi 4 hole pattern | fail (Mounting holes) | fail | Mounting holes | yes | centred (no screw-hole pattern found), 0° | 3.0 |
| F4 | Walls too thin | 0.6 mm walls and floor | fail (Wall thickness) | fail | Collision; Connector access; Local thinning; Wall thickness | yes | screw-hole pattern, 0° | 3.3 |
| F5 | Thin bridge | USB openings stop 0.5 mm below the top edge | fail (Thin bridge) | fail | Thin bridge | yes | screw-hole pattern, 0° | 2.7 |
| F6 | Lid holes off | lid screw holes 1.5 mm off the case holes | fail (Lid screws) | fail | Lid screws | yes | screw-hole pattern, 0° | 2.6 |
| F7 | No standoffs | board lies on the floor; pins under the PCB hit it | fail (Collision) | fail | Collision; Connector access; Mounting holes | yes | centred (no screw-hole pattern found), 0° | 4.1 |
| F8 | Case too low | 2 mm lower: USB and Ethernet hit the lid | fail (Lid) | fail | Connector access; Lid | yes | screw-hole pattern, 0° | 2.7 |
| E1 | Reference case as STL | same as G0, but mesh files (no hole geometry) | pass | pass with warnings | - | yes | centred (no screw-hole pattern found), 0° | 44.3 |
| E2 | Independently modelled case | other code, other coordinates, rotated 90°, 2.5 mm walls, 4 mm standoffs, no lid | pass | pass with warnings | - | yes | screw-hole pattern, 90° | 2.4 |
| E3 | Independent case as STL | E2 as a mesh: the board can only be centred | unknown | pass with warnings | - | n/a | centred (no screw-hole pattern found), 90° | 40.8 |
