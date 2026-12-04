# Phase 2 development contract

## Configure and operate

A Packing Manager configures a station with its company, warehouse, outgoing operation types and
authorized users. Operators also need native stock read access; packing groups grant no Inventory
privileges. Policies are inactive by default. An active policy can permit quantity entry and supervisor
manual verification. Each session captures its immutable applicable policy; subsequent policy edits
do not relax that session.

Open Packing Proof → Packing Station or Pending Deliveries. Select a workstation, search by delivery,
origin/sales reference, customer or existing carrier tracking reference, and explicitly select a result.
Start/resume the session, create/select a parcel, scan a product variant barcode and press Enter.
Supply the exact assigned lot/serial name for tracked items. Review remaining quantities and parcel
contents. Correct mistakes with a reason; Review Items succeeds only when every intended requirement
matches. A delivery smart button opens revisions, each with Open Packing Station. Item review is
separate from weight/photo evidence and final approval. No sales order or carrier is required.

## Verified Odoo 20 APIs and shipment quantities

The local Community source uses `stock.move.product_uom_qty` for demand, `quantity` for assigned
quantity, `uom_id`, `stock.move.line.quantity`, `picked` flags and `_get_picked_quantity()`.
If any live move is picked, only picked moves and their picked details define this shipment.
Otherwise, positive assigned details define the proposed shipment, matching native pre-completion
selection when no picked choice has been made. Unassigned demand can belong to a later partial
delivery. Demand and full sales-order quantities are never used as fallbacks.

Requirements capture each intended detail's variant, move UoM, quantity, tracking and lot/serial.
Cancelled moves are excluded. Draft/done moves, non-shippable goods, over-demand assignment, negative
quantities, incompatible units, missing tracked identities and duplicate serial assignments are rejected.
Resolve assignment in Inventory first. Packing initialization never reserves stock, changes its
assignments, creates movements, validates a delivery or creates a backorder.

UoMs use `relative_uom_id` trees and `factor`, not old `category_id` or per-unit rounding fields.
`_has_common_reference` verifies compatibility; `_compute_quantity(round=False)` normalizes quantities;
native `round`, `compare`, `is_zero` use Product Unit decimal precision. Zero, negative, nonfinite,
boolean and unsupported-precision quantities are rejected. Standard Units requires whole units;
measured UoMs support fractions within configured precision when quantity entry is enabled.
Serial moves must use the product UoM and exactly one unit per serial detail.

Other verified APIs: `stock.package`; `stock.lot.name`; picking `carrier_id`/`carrier_tracking_ref`
from Community `stock_delivery`; `ir.access(operation, domain, group_id)` and relational access domains;
The installed frontend is OWL 3: `proxy`, `signal.ref`, writable `computed` models, `useProps`,
`onMounted`/`onPatched`, explicit `this` template bindings and escaped `t-out` are used. Action
registry, ORM/notification services and router state come from installed Community web.
Existing `stock`, `sale_stock`, `delivery`, `stock_delivery`, `mail`, `web` dependencies are retained.
No Enterprise barcode assets or core/vendor/third-party/unrelated addon source changes are needed.

## Lifecycle and delivery changes

Controlled methods implement draft → packing → review and review → packing. Review locks mutations
until Resume Packing clears the previous item-review actor/time. Authorized station supervisors can
cancel incomplete sessions with a reason. Cancelled/superseded history remains immutable. There is
no transition to verified/completed and no hard quantity/identity manager override in this phase.

The canonical SHA-256 snapshot includes delivery state/company/warehouse/operation, recipient and
tracking, move identities/demand/quantity/picked flags, detail identities/quantities/UoMs/picked flags,
lots/serials and source/result packages, tracking configuration, unit factors/reference trees and
quantity precision. Scans and item review compare the snapshot under locks.

Stock detail foreign keys use SET NULL so Odoo can replace stock lines. A separate immutable
`stock_detail_snapshot_id` plus the captured facts retain their historical identity. A changed
delivery rejects new acceptance and preserves all history. A station supervisor can supersede the
stale incomplete session with a reason and start its linked revision. Nothing is copied: rescan the
current stock assignment. If the new assignment is ineligible, resolve it in Inventory first.

## Barcode and tracking rules

Unique matching expected variants are accepted. Unknown/wrong/ambiguous/excess/invalid-unit/tracking
mismatches create rejected events without allocations. A supervisor may explicitly resolve an
ambiguous barcode only to a product actually matched by the indexed barcode lookup; a supplied
product ID alone cannot bypass matching. Native barcode uniqueness usually prevents ambiguity;
the defensive test simulates legacy/corrupt matching results without fabricating acceptance.

Manual verification requires station authorization, policy permission, supervisor role, a required
product identity and reason. Quantity and tracking checks still apply. Events distinguish manual
verification from barcode scans. Default policy denies both manual verification and quantity entry.

Tracking input matches an existing `stock.lot.name` for the exact product and intended assignment.
Generic product barcodes cannot verify serials. A serial can have one current allocation across all
parcels. Lots can span parcels up to their intended quantity. No lot/serial is created and scanning
never changes reservations. Packaging barcodes, GS1 parsing and alternative move UoMs for serials
are excluded with explicit rejection/documentation.

## Multi-parcel allocations and corrections

Parcels are logical. Their creation/switching/renaming never creates or changes native packages.
Native package facts come from real stock records. Parcel references are unique per session. An
empty parcel with no events, exceptions, allocations or evidence can be removed through the service;
history-bearing parcels remain. Parcels with evidence cannot be renamed.

Each accepted event owns one allocation through unique `source_scan_id`. A batch spanning several
stock details produces separate identity-specific events and a root request response listing them.
Total acceptance is checked before any allocation is created. Verified quantities derive from all
parcel allocations; clients cannot write them.

Corrections act on a complete accepted event, require a reason and packing state, and preserve
product/lot/serial identity. A reversal creates a compensation and zeros the original allocation;
a transfer also creates an origin-linked replacement event/allocation at the eligible destination.
Original events remain unchanged. Unique reversal/source constraints prevent repeated counting.
Operators correct their own events; station supervisors can correct another actor's. Batch events
can be reversed and the correct amount rescanned with authorized quantity entry; there is no partial
event rewrite. Cancelled, superseded or completed evidence cannot be corrected.

## Security, concurrency and idempotency

Direct ORM/import/RPC audit creation, writes, state changes and history deletion are denied, including
for managers. Session metadata derives from authenticated actor, company and server time. Services
check native stock access, session, station assignment and company before narrowly elevated immutable
audit-child writes. Elevation never reads deliveries/products; a bounded elevated session lookup only
detects hidden duplicates, then reauthorizes without returning their data. Private helpers are not RPC
entry points. Operators can collaborate at authorized stations. Supervisors can inspect allowed-company
history but must be assigned to the station for operational actions. No approval action is exposed.

Lock order: picking → moves by ID → details by ID → session. Custom picking/session lock versions
are incremented transactionally to force conflicting REPEATABLE READ transactions to retry rather
than continue from stale snapshots. Cache invalidation/re-read occurs under locks. Native Odoo RPC
retries serialization failures; external ORM consumers must retry the entire transaction. Business
methods never commit. Database constraints backstop active sessions, revisions, parcel references,
request UUIDs, allocation sources and reversals.

Each logical scan has a UUID and canonical payload fingerprint. UNIQUE(session_id, request_uuid)
prevents duplicates; changed-payload reuse is rejected. Authorization precedes UUID lookup; another
actor's UUID response is not exposed. Same-request retries return the stored original result; each
intentional new unit uses a new UUID.

Transient rejected attempts are diagnostic resolved exceptions documenting that no allocation changed.
They do not block an otherwise correct review. Persistent Missing Quantity and Delivery Changed issues
are deduplicated by session/type. Missing quantities resolve only when all item checks pass; remaining
open issues are preserved/superseded by revision. No hard failure can be approved.

## Interface reliability

The OWL client action supplies delivery search, server summaries, product images/requirements,
remaining quantities, lot/serials, parcel contents, recent 40 events and controlled correction/review
actions. Full history remains in Scan Records. Summary counts lines, never unlike UoM totals.
Strings are escaped via OWL, labels are translation-ready, and status uses text as well as color.
Responsive white/theme-compatible surfaces and large controls support desktop/tablet operation.

USB/Bluetooth keyboard-wedge scanners and manual typing use the focused input/Enter. Repeated
keydown events and simultaneous submissions are guarded. There is no global keyboard capture.
Supported Odoo ORM, notifications, action registry and router APIs handle navigation/network state.
After uncertain scan RPC failure, the original UUID/payload is retained; delivery selection
is locked until retry. A new logical scan is never submitted automatically. Server quantities/session
selection restore from the URL on a fresh page load. Browser storage is not a ledger: tab sessionStorage
holds only the pending request envelope, scoped by authenticated user/session, to preserve its UUID
across refresh. It never supplies quantities or acceptance. Closing the tab can discard that envelope;
inspect the restored server history before a new intentional scan. If tab storage is unavailable,
the client warns the operator to keep the page open until the request is acknowledged.
Business-error responses roll back the transaction and release the pending input.

## Tests and reproducibility

Use only disposable databases. Scripts pin `gt_pps_phase2_20261204`; a separate clean install/targeted
run used `gt_pps_phase2_target_20261204`. Precreate `.test/runtime/sessions` with inherited workspace
permissions on this Windows host. From the addon directory, using the project's virtualenv Python:

```text
.test/run_phase2.py static
.test/run_phase2.py suite
.test/run_phase2.py concurrency
.test/run_phase2.py browser
.test/run_phase2.py ui-demo
.test/run_phase2.py ui-capture
.test/run_phase2.py preserve
# Run the suite/module upgrade, then:
.test/run_phase2.py verify
node --check static/src/station.js
```

The native suite excludes the separately attempted browser class. Eight standalone races use committed
fixtures/independent cursors outside Odoo's registry-locked test loader, with whole-transaction retries.
The exact business scenario is `TestBusinessDemo.test_required_demonstration`; a dedicated company
prevents committed race fixtures from colliding with WH/OUT/00052. Separate tracking fixtures cover
lots/serials. A 100-line test reports actual timings/query counts in the log. The preservation script
hashes audit rows and any existing image bytes before/after upgrades, including per-table row counts.

Native HttpCase/browser_js tests cover scanner key submission, restored server state and losing a
real accepted response followed by retry. A usable Chromium process is required: a skip is not a pass.
The browser command fails acceptance when a mandatory test is skipped or undiscovered, even if
Odoo's own process exits successfully. Set ODOO_BROWSER_BIN to a usable Chromium executable when
running in another permitted environment. Scanner focus is restored after DOM patching. Dynamic
parcel/workstation options use explicit selection bindings to keep the visible selection consistent.
Audit inspection menus are grouped under Audit Records to keep tablet navigation practical.
`ui-demo` drives the exact scenario through real keyboard events/RPC, reloads during an uncertain
accepted request, verifies the original UUID/result and saves browser evidence. `ui-capture` opens
that committed review session read-only, checks settled desktop/tablet layouts and captures real
screenshots without changing the ledger. Run fixture creation separately from the native transaction
suite to avoid conflicts with its uncommitted standard-company/cron configuration fixtures.
See `.test/PHASE2_REPORT.md` and `.test/PHASE2_TRACEABILITY.md` for actual results. Historical failures
are retained and never counted as passes.

## Phase 3 prerequisites and limitations

Retain the passing Phase 2 security, concurrency and real-browser checks when extending the workflow.
Static XML/JS checks alone cannot replace actual scanner-style input, reload and network-retry tests.
No real scanner hardware certification is claimed; the supported device contract is keyboard input.

Phase 3 must add atomic authorized photo capture/upload and weight evidence using Phase 1's private
attachment/checksum guards. Bind evidence/reviews to current session/parcel/snapshot facts; invalidate
dependent results on correction/revision. Phase 4 must enforce native picking completion, wizard and
backorder paths without bypassing stock access or changing valuation. No such hooks are overridden.
Scale hardware, camera capture, manager weight/photo approvals, video, AI recognition, marketplace
APIs, portal, final evidence PDF, premium dashboard, Apps Store index and release ZIP remain excluded.
