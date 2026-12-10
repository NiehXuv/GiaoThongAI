# Camera zones for the SUMO model (hcm_v6.net.xml)

Prepared by CAP-08 (Nguyen Tuan Kiet). Regenerate with `study/sumo_package.py`.

Thirteen of the city's traffic cameras look at roads in the network. On each one we drew zones over the road lanes,
named after the SUMO edge they cover. Every new camera picture (about one per camera every 13 s) is run through a vehicle
detector, and the vehicles whose wheels are inside a zone are counted. That gives vehicles, PCU and PCU/km per zone.
This package says where each zone sits on the network, and gives the measured values.

## Files
| File | What it is |
|---|---|
| `camera_zones_sumo.csv` | One row per zone. `edge` and `zone_on_edge_m` (metres from the edge start) say where it is. `role` says whether it covers the last metres before a junction (queue) or the first metres after one (departures). `traffic_seen` says how the camera sees the vehicles: front, rear or side. Also: `lanes`, the zone length (estimated from the picture, about 20 % on cameras with lane dashes and 35 % on the others), `beyond_edge_m` (the camera sees further than the SUMO edge goes), `lamp_timing` (junctions whose signal lamp the camera can read) and `caveat`. Zones `J3` and `J13` are vehicle counts inside a junction, with no edge. |
| `camera_detectors.add.xml` | 36 lane-area (E2) detectors, one per lane of each zone, placed exactly over the camera zones. Period 60 s, output `camera_detectors_out.xml`. Tested with SUMO 1.28 on `hcm_v6.net.xml`. |
| `density_by_period.csv` | Measured values per camera, zone, day type (weekday / weekend) and period. Rows with a `zone` are one SUMO edge: use `vehicles_mean`, `pcu_mean`, `pcu_per_km_mean` and `pcu_per_km_p90`. Rows with an empty `zone` are the whole camera picture. |
| `live_density.csv` | The same values in real time, one row per camera and zone, refreshed every 30 s while our monitor runs. |
| `signal_timing.csv` | Measured signal cycles. Rows with `source` = `light:*` are read from the lamps (J1, K0, J8) and are the reliable ones. |
| `camera_sumo_map.csv` | Which camera sees which edges, with the evidence. |
| `sumo_vtypes_hcmc.add.xml` | Vehicle types (motorbike, car, bus, van/truck) and the measured mix. Run with `--lateral-resolution 0.8`. |

## How to use it
1. Add `camera_detectors.add.xml` to the additional files of the `.sumocfg`.
2. **Calibrating demand per period:** for each zone, add up the detectors of its lanes. `meanVehicleNumber` = vehicles in the zone, averaged over the period. Compare it with `vehicles_mean` in `density_by_period.csv` for the same zone, day type and period, then adjust the flows feeding that edge until the two match. Or compare densities: vehicles / zone length, PCU with motorbike 0.3, car 1, bus/truck 2.5.
3. **Real time (TraCI):** read `live_density.csv` every 30 s and compare each zone with `traci.lanearea.getLastStepVehicleNumber` over its lane detectors.
4. **Signals:** use the `light:*` rows of `signal_timing.csv` for J1, K0 and J8. K0 is a real signal (the model has it always green).

## Things to know
- Measured counts are a **lower bound** until our hand-count check is done: the detector misses some motorbikes, especially at dusk and night. Correction factors will follow.
- `TTH 250 -E0_1` covers only the last 14 m before the K0 stop line, so it shows queue density, not the density of the whole edge.
- TTH 396 is a camera an operator sometimes turns. Pictures taken while it was turned are left out.
- Where `beyond_edge_m` is set, the camera's zone is longer than the SUMO edge. The measured density still describes that street; the detector covers only the part inside the network.
- Edges without a camera (55 of 70) have no measured values yet. Estimates from the Google-traffic captures will follow.
