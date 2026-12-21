# Retry results: one injected defect each

- Scenarios: 9. Passing on the first attempt: 0/9. Passing after retry: 9/9.
- Average attempts: 2.00 (maximum 4).
- False successes (generator self-check passed, independent verification failed): 3 of 9 first attempts; 3 of the 12 attempts the self-check passed.

| scenario | start | first attempt | self-check on first attempt | false success | repairs | attempts | final |
| --- | --- | --- | --- | --- | --- | --- | --- |
| S0_pipeline_defaults | pipeline settings: openings only where the board hits the wall | fail (Connector access) | pass | yes | open connectors up to 0.6 mm from the wall | 2 | pass with warnings |
| S1_no_openings | no connector openings | fail (Collision, Connector access) | fail | no | cut connector openings | 2 | pass with warnings |
| S2_cavity_too_small | cavity 84 x 55 mm | fail (Clearance, Collision, Connector access) | fail | no | cavity -> 87.0 x 58.0 mm (1.0 mm per side) | 2 | pass with warnings |
| S3_standoffs_shifted | standoffs 2 mm off | fail (Mounting holes) | fail | no | move standoffs to the board's hole pattern | 2 | pass with warnings |
| S4_walls_too_thin | 0.6 mm walls | fail (Collision, Connector access, Local thinning, Wall thickness) | fail | no | walls 0.6 -> 2.0 mm | 2 | pass with warnings |
| S5_thin_bridge | USB openings leave 0.5 mm at the top | fail (Thin bridge) | pass | yes | open thin bridges above openings up to the top edge | 2 | pass with warnings |
| S6_lid_holes_off | lid holes 1.5 mm off | fail (Lid screws) | fail | no | lid screw holes back onto the case bosses | 2 | pass with warnings |
| S7_no_standoffs | no standoffs | fail (Collision, Connector access, Mounting holes) | pass | yes | add standoffs under the board | 2 | pass with warnings |
| S8_case_too_low | cavity 2 mm lower | fail (Connector access, Lid) | fail | no | cavity height +2 mm -> 21.6 mm | 2 | pass with warnings |
