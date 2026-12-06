# MineFleet360 — Enterprise product qualification

Target: competitive mining operations software for mixed fleets and African field conditions.
This document defines acceptance targets, not verified market superiority or current SLA.

## Reference capabilities

- Cat MineStar Fleet: operational visibility, haul cycles and dispatch optimization.
  https://www.cat.com/en_US/by-industry/mining/surface-mining/surface-technology/fleet.html
- Komatsu Modular: integrated dispatch and operational intelligence.
  https://www.komatsu.com/en-us/technology/smart-mining/modular
- Michelin MEMS 4: continuous tire pressure and temperature monitoring.
  https://business.michelinman.com/mines-quarries/services-mining-quarries/michelin-mems-4
- Bridgestone iTrack: live monitoring and pressure/temperature alerts.
  https://bmst.bridgestone/control-center/

## Release gates

- Premium shell, consistent components, keyboard focus and real screenshots at 390, 768 and 1440 px.
- Authenticated dashboard: actual data, freshness indicators, no invented operational metrics.
- Permission-aware navigation and site isolation; retain existing API and RLS enforcement.
- Field workflow offline recovery, duplicate prevention and visible synchronization state.
- Wheel telemetry: authenticated ingestion, concurrent replay tests, calibrated OEM thresholds,
  physical hardware qualification, clear separation of simulated readings.
- Pilot evidence: cycle times, dispatch response, task completion, alert latency, restore tests.
- Measure p95 latency and errors on a documented staging workload; do not claim an SLA without evidence.
- Validate a signed candidate on staging, including MFA, backup and rollback, before production approval.

Never market autonomous haulage or certified safety functionality without independent evidence.
