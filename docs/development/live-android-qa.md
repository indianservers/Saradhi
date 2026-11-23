# Local Android and browser delivery QA

The 27 October 2026 continuation exercised a synthetic courier journey through the physical
Android device over ADB and the live company browser. No emulator, Telegram, unit/integration
suite, or generated load was used for this continuation. Read-only persisted-state observations
supplemented the UI evidence; no order, assignment, payment, or delivery transition was written
with a fixture script.

## Local configuration

- API: loopback `127.0.0.1:18000`; USB reverse maps device port 8000 to it.
- Company browser: `http://localhost:3000`, with server-only `API_BASE_URL` pointing to 18000.
- Sandbox payment completion is enabled in ignored `.env`, with a generated private webhook
  secret. Razorpay remains disabled. No real money is charged.
- PostgreSQL 17.11 on project port 5433 now uses a Quickbuddy-local copy of its toolchain.
  The original shared binaries and unrelated database on 5432 were not changed. A pre-change
  dump is in ignored `.local/qa/pre-spatial-dev.backup`.
- PostGIS 3.6.2 came from the official
  [Windows release distribution](https://postgis.net/documentation/getting_started/install_windows/released_versions/).
  Only `quickbuddy_dev` was spatially enabled. Revision `20261027_0026` adds validated polygon
  storage when PostGIS is already installed. Without the extension, courier checkout continues
  to fail closed. Install the extension before applying that revision for a new spatial database.
- `tools/qa_live_delivery_setup.py` refuses non-local/non-development databases and prepares only
  synthetic serviceability, capability, capacity, fee, address, and window prerequisites. It does
  not create or advance orders. The demo partner profile used synthetic identity/document,
  nominee, and insurance fixture values; these are not real verified documents or coverage.

## Test builds

Build customer and merchant with `API_BASE_URL=http://127.0.0.1:8000` in debug mode.
The partner QA build additionally uses `ENABLE_LOCAL_TEST_ROUTE=true`. This explicit compile
flag works only for a non-production app environment and the exact loopback API URL. It displays
synthetic-GPS controls, sends `location_source=test_injected`, and does not read device GPS.
The API rejects injected samples unless development/test sandbox mode is enabled. Normal builds
omit the flag. Route movement occurs only when a tester selects a labelled point; a foreground
heartbeat republishes the stationary sample with its actual publication timestamp.

The physical run used the existing authenticated recipient-acknowledgment completion policy.
It did not add an OTP, bypass food-readiness/kitchen dependencies, invent a road ETA, or simulate
physical GPS movement. The order used a future merchant slot; the current manual transition
policy permits fulfillment before that slot, so scheduled-arrival gating is not validated.

## Evidence and limits

Ignored `.local/qa/live-only-results.html` and `.json` hold the 90-case checklist.
`live-durable-state.json` correlates the completed customer order, merchant order, delivery task,
payment, reservation, stock, and single receipt/pickup confirmation records. PNG evidence includes
payment confirmation, kitchen completion, pickup gating, matching customer/company GPS samples,
stale-location removal, and post-delivery location cutoff. `live-request-metrics.json` measures
observed local UI traffic only; it is not a load benchmark or a production-capacity claim.

Three-partner proximity selection, concurrent journeys/workers, real-device GPS permissions,
real background GPS, road-routing ETAs, and unsupported catalogue/communication branches remain
unverified or unavailable. A customer cart used only for final quote verification was cleared,
and the synthetic partner was returned offline at the end of the test.
