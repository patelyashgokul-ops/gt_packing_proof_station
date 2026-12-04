# Phase 4 development

Golok Technology · `gt_packing_proof_station` · Odoo 20 Community · USD 129.

## Release gate

`active` continues to mean that a policy is available to the packing station.
`delivery_enforcement` is a separate, default-off, server-validated setting.
`_enforcement_release_ready()` returns **True** in the Phase 4 release source.
This makes explicit manager activation available; it enables no policy by default.
The gate's failure behavior is tested independently, as is real activation
without a fixture override. Neither client context nor a public business method
can alter the private release decision. See the actual acceptance report before
deploying; availability alone is not a substitute for its recorded decision.

## Installed stock APIs

The installed source is `C:/PycharmProjects/odoo20/odoo-20.0`.
This implementation uses Odoo 20 `stock.move.uom_id`, `quantity`, `picked`,
`_get_picked_quantity()`, `stock.move.line.uom_id`, `quantity`, `picked`, `lot_id`,
`package_id`, and `result_package_id`. Native packages are `stock.package`.
It does not use older `quantity_done`, `reserved_uom_qty`, or `stock.quant.package` APIs.

`stock.picking.button_validate()` confirms draft moves, checks standard sanity,
calls `_pre_action_done_hook()`, and may return a wizard. That hook marks all moves
picked if none was picked, then decides whether to return a backorder wizard.
`stock.backorder.confirmation.process()` and `process_cancel_backorder()` call
`button_validate()` with native backorder contexts. There is no packing skip flag.

`stock.picking._action_done()` delegates to `stock.move._action_done(cancel_backorder=...)`.
That method filters picked moves/details, splits unfinished demand through
`stock.move._create_backorder()`, calls `stock.move.line._action_done()` (quant
updates), writes move completion, and creates the native backorder picking.
The addon checks packing **before** this splitting. Delivery validation buffers
captured proof until the full native picking method returns successfully with
`date_done`, then finalizes. Direct full-shipment move completion finalizes after
the native move method succeeds. A post-completion comparison also checks
the completed native detail identities and quantities before snapshot insertion.
No custom method creates backorders, edits quants, or recursively validates.

Direct full-shipment move completion is guarded. Direct detail completion and
direct writes/imports of a completed stock state are rejected for enforced
deliveries outside the trusted native completion scope. The scope is a Python
ContextVar bound to the database cursor and allowed picking IDs, not RPC context.
Batch validation naturally reaches the same move boundary. Standalone inventory
adjustments and moves without a covered outgoing delivery are outside this scope.

Odoo 20 returns use `stock.picking._create_return()` and native `return_id`;
there is no assumption that an older return wizard remains installed.

## Readiness and shipment identity

The guard reuses Phase 3 `_readiness()` and `_verification_facts()`. It checks
the unique current verified session, company/station, immutable applied policy,
final fingerprint, quantities per native detail/product/UoM/lot/serial, accepted
allocations, current measured weights and approvals, required photos, private
attachment ownership, and SHA-256 of actual original image bytes. Errors name the
delivery and include actionable readiness blockers without shipping label contents.

The effective picked-detail selection is fingerprinted. Native conversion from
no picked flags to all picked flags is normalized when the effective shipment
does not change. Demand, actual quantities, UoMs, tracking, packages, operation,
company, customer, and carrier changes otherwise remain stale-session signals.

Only internal-location-to-customer warehouse outgoing operations are eligible.
Incoming, internal, customer receipt returns, cancelled pickings and unconfigured
outgoing transfers do not acquire packing requirements. Dropshipping and covered
nonstandard source/destination combinations are rejected explicitly. Historical
done transfers are not retroactively validated. Completed packed stock identities
and quantities cannot be edited through ordinary ORM mutation paths; returns and
replacement pickings remain separate stock operations.

## Partial shipments and parcels

Requirements use actual selected native detail quantities, converted using the
installed UoM APIs, not sales quantities, demand, or reservation assumptions.
For demand 10 / shipment 6, the first snapshot records six, and native stock
creates the remaining backorder for four. Packing sessions, approvals, scans and
photographs are not copied to the backorder. Both create/cancel-backorder choices
use standard stock behavior. Opening/closing a wizard produces no snapshot.

Logical evidence parcels do not claim to be native stock packages. A linked
parcel must match each allocated detail's native result package. Duplicate mappings
and package reassignment are blocked. Snapshots retain native package names/IDs
even when the package is subsequently reused. No native package is fabricated,
required for logical parcels, or silently repacked by this addon.

## Transaction and concurrency design

Operational services first share-lock the stable operation-type row, then lock
picking -> ordered moves -> ordered details -> session. Completion writes the
picking lock version, invalidates caches and rechecks authoritative facts.
Native stock mutation uses the same parent lock, including creation, preventing
new detail phantoms. Policy activation/revision updates a dedicated version on
the operation row before locking affected pickings and the policy. Its exclusive
lock serializes scope changes, including previously absent policies and pickings
created by transactions with older snapshots. Distinct deliveries retain
compatible shared scope locks. Completion also share-locks product templates,
variants, UoMs, lots and packages before checking current master-data facts.
Repeatable-read serialization failures require the usual **whole transaction**
retry. No business method commits. ContextVar scopes always unwind in `finally`.

A savepoint contains the full native picking completion and custom finalization;
direct move completion also has its own savepoint. A failed
native operation or snapshot insertion rolls back both. Database uniqueness on
session and picking prevents duplicate authoritative snapshots. Retry/duplicate
validation cannot generate a second snapshot. Report rendering is separate from
stock completion and does not mutate packing or stock state.

Independent-cursor tests cover reopening, quantities, serials, duplicate
validation, policy revision/activation, old-snapshot picking creation, photo
replacement, parcel correction, approval and product weight changes. Third-party
extensions introducing different mutation/completion paths need separate
integration acceptance and must preserve the documented lock order.

## Historical storage and tracking

`gt.packing.shipment.snapshot` schema version 1 stores deterministic JSON content
and searchable historical summary columns. JSON holds product names/references,
barcodes, quantities/UoMs, lot/serial names, parcel allocations, captured weight
results/tare/tolerance, evidence attachment references/checksums, approval reasons
and facts, applied policy, warehouse/customer identifiers, personnel and times.
Images remain in their original protected attachments; snapshot/audit records do
not duplicate full-resolution binaries. A SHA-256 covers canonical sorted-key JSON.

Captured product weight facts include a `missing` marker. When any product in a
parcel has that marker, stored numeric weight subtotals are not a complete known
expected weight. Historical screens/PDFs display expected weight as Unavailable
and difference/variance as Not calculable, while retaining any actual measured
weight. A permitted missing-weight approval stays an exception. Later product
master weights cannot fill that historical gap or silently turn it into a pass.

Never rewrite version 1 completed content during upgrades. A future schema must
use a new version and an explicit compatible renderer. New optional display
fields may be derived from the captured content without recapturing master data.

`stock_delivery` provides `carrier_id` and `carrier_tracking_ref`. Both may be
absent. Later changes append `gt.packing.tracking.event` with previous/new
reference, carrier name, authenticated actor and time. Origin is
`native_record_unspecified` for standard field writes: the addon cannot infer
carrier origin. The authorized, reasoned tracking amendment service records
`manual` through a cursor-bound server capability; caller context cannot forge
carrier origin. Standard sudo carrier updates
remain supported; ordinary manual changes require packing manager permission.
The authorized amendment wizard permits a reasoned tracking correction or note,
preserving the original snapshot and recording an append-only amendment.
No shipping labels are purchased and no external API is called by this addon.

Core `stock_delivery._send_confirmation_email()` can call `send_to_shipper()`
through stock confirmation notification hooks. External provider side effects
cannot be undone by a PostgreSQL rollback; this addon does not claim otherwise.
Actual provider timing and each additional connector require separate integration
acceptance before use with enforcement.

## Policy revisions and cancellations

Enforced policy edits cannot silently weaken/deactivate requirements. Managers
can use `revise_requirements(changes, reason)` for a reasoned version increment;
the event preserves prior/new values and exact company/operation scope. Existing
session snapshots remain unchanged and current-policy disagreement blocks
completion until an authorized new packing revision is made. Completed snapshots
remain unchanged. `create_packing_revision(reason)` preserves the old session,
cancels it through the controlled lifecycle and starts an empty new revision.
No scans/photos/approvals carry forward. Completed sessions cannot be revised.
The controlled policy revision service is an authenticated manager ORM/RPC API;
policy forms deliberately reject direct requirement edits after activation.
Use `revise_requirements(changes, reason)`, then `create_packing_revision(reason)`
on each affected active session. The service clears final verification, moves
verified sessions to review, invalidates approvals, and records old/new scope
facts. A dedicated policy migration wizard is outside this implementation.

Native cancellation preserves all packing rows and appends a cancellation event;
the active incomplete session becomes cancelled. Original completed evidence is
independent of native returns. Replacements require their own covered session.

## Audit and security

Existing scan and evidence histories remain authoritative source records.
`gt.packing.audit.event` adds a paginated timeline with a session-unique sequence,
server-generated actor/time, category, result, related facts and reason. Generic
record creation/write/unlink are denied. Policy history is separately append-only.
Events cover session/parcel lifecycle, allocation changes, accepted/rejected and
corrected scans, item review, weight recording/correction/invalidation, uploaded
and replaced photographs, exception/review/approval/resolution/invalidation,
verification, completion, snapshot creation, tracking and reasoned amendments.
Source references reuse detailed histories without duplicating binary data.
The existing workflow JSON is retained for compatibility; it is not represented
as backfilled new events. New events begin when the Phase 4 code is installed.

Returned rejected scan attempts persist when their RPC transaction succeeds.
Raised errors, failed stock operations, and their audit events roll back together.
There are no independent commits to retain failed transaction audit rows. Audit
records do not establish that rolled-back or unobserved attempts occurred.
The existing protected attachment model rejects replacement, reassignment,
public URLs/tokens, writes and deletion even through ordinary privileged ORM calls.

All new session-owned models use the existing company and parent-access rules.
Reports authorize every requested record, linked session/delivery/company and
photograph before preparation. No report authorization uses sudo. Native routes
remain authenticated and packing responses receive private/no-store headers.
Cached PDF attachments are not enabled. Reports are never automatically sent.
Application protections/checksums do not prevent privileged database/filesystem
administrators from changing storage, and are not legal-grade immutable evidence.

## Reports and workspaces

Final QWeb PDF uses completed snapshots only. Draft reports clearly say
`DRAFT - PACKING REVIEW` and are allowed only for active incomplete sessions.
Final reports say `FINAL SHIPMENT EVIDENCE`. Reports include company header,
historical shipment/products/parcels/weights/photos/exceptions/personnel,
fingerprint/schema and original completion date, later tracking history, and
evidence limitations. Approved missing photos are labelled missing, never drawn
as evidence; approved mismatches retain their mismatch outcome.
Images use private stored thumbnails with bounded size/aspect ratio. User text is
escaped. The A4 report uses repeated table headers and bounded photos. Native
date fields use Odoo timezone formatting; explicit JSON timestamp text is labelled
UTC. No external image URLs are accepted. Company header presentation uses the
current company identity, while historical company name is separately recorded.

Installed report APIs: `ir.actions.report` (`group_ids`, `paperformat_id`,
`report_name`, `qweb-pdf`), `_get_report_values`, `_render_qweb_html`, and
`_render_qweb_pdf`. **`report_file` no longer exists** in this installed build.
Native test-mode HTML fallback is explicitly disabled with
`force_report_rendering=True` when checking actual PDFs.

Packing Proof now has Packed Shipments, Evidence Library and Audit Timeline.
Standard delivery navigation and validation buttons remain native. The delivery
form displays packing requirement/status, references, blocker summary, parcel
count and verification/completion times with authorized related navigation.

## Reproducing acceptance

Use `C:/PycharmProjects/odoo20/.venv/Scripts/python.exe .test/run_phase4.py MODE`.
Modes: `install`, `target`, `suite`, `browser`, `concurrency`, `upgrade`, `static`,
`javascript`, `fresh`, `quant`, `shipment-browser`, `release-gate`, `upgrade-clean`,
`preserve`, `verify`, `environment`, `finish`, `fresh-final`, and `cancellation`.
Only disposable `gt_pps_phase4_20261204`, `gt_pps_phase4_clean_20261204`,
`gt_pps_phase4_final_20261204` and `gt_pps_phase4_release_20261204` are used.
`business-browser` runs the standalone two-user sample journey; `latest-clean`
runs focused guard/audit regressions separately. Concurrency/preservation run on the clean
database separately from native transactional tests. Prior phase databases are not
upgraded by this runner. Logs, failed attempts and real generated artifacts are
retained under `.test/`. See `.test/PHASE4_REPORT.md` and traceability for actual
executed counts and the release decision; the presence of a test is not a pass.

## Phase 5 prerequisites

Use the final acceptance decision and source manifest recorded under `.test/`.
Preserve schema-version-1 historical facts and original attachments, compatible
renderers, stock authority and documented lock ordering. Repeat supported
browser/PDF/concurrency/multi-company acceptance for deployment-specific
connectors and extend the existing regression suite for Phase 5 changes.
No excluded hardware/video/AI/portal/marketplace/label/refund/blockchain feature,
Apps Store page, customer ZIP, or premium dashboard is included in Phase 4.
