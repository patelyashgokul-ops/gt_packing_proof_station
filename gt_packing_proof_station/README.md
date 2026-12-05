# Packing Proof Station

Golok Technology | gt_packing_proof_station | Odoo 20 Community | USD 129 | OPL-1

Packing Proof Station verifies delivery items, parcels, weights and photographs,
then links the evidence to standard Odoo shipment completion. Standard stock
moves and quants remain the inventory ledger.

Phase 5 adds a manager dashboard, operational analytics, historical reporting,
authorized standard exports and packing workstation refinements. Read the
[customer and analytics guide](docs/PHASE5.md) for configuration, workflow,
metric definitions, security, exports, backup and troubleshooting. Actual Phase 5
verification and remaining release gates are recorded in
[the Phase 5 report](.test/PHASE5_REPORT.md). Support: patelyash.gokul@gmail.com.

Read the [Phase 4 report](.test/PHASE4_REPORT.md) for the actual release decision,
executed counts and remaining limitations. The [development guide](docs/PHASE4.md)
documents installed APIs, locking, schema versioning and reproduction commands.
[Requirements traceability](.test/PHASE4_TRACEABILITY.md) maps T01–T83.

## Configuration and stock completion

No policy is enforced by default. An active policy makes packing configuration
available; Delivery Enforcement is a separate manager-controlled setting for a
particular company and warehouse outgoing operation. Receipts, internal
transfers, customer returns and unconfigured outgoing operations retain standard
Odoo behavior. Covered dropshipping/nonstandard operations are rejected.

The guard extends installed stock.move._action_done before native splitting and
quant updates. Standard UI/RPC validation, native backorders, automated/batch
delegation and direct full-shipment move completion reach it. Covered direct
detail completion and completed-state writes/imports are rejected. Caller context
cannot disable protection. Packing groups grant no stock privileges.

Checks use actual selected detail quantities and exact product/UoM/lot/serial
identities, all parcel allocations and any native package mappings, current
weight/photo evidence, specific permitted approvals and original image checksums.
Hard item-integrity failures cannot be approved. Changed shipment facts require
authorized correction and a fresh packing revision, preserving prior history.

## Partial shipments and historical evidence

For demand 10 and shipment 6, packing verifies six. Odoo creates the remaining
backorder for four; it needs its own session, scans, photos and approvals.
Logical parcels are distinguished from linked native stock packages. The addon
never silently changes native package contents.

Only successful native completion finalizes the session and creates one
database-unique snapshot. Native completion and custom finalization share a
transaction/savepoint; failures roll back together. Reports render separately.
Opening a confirmation wizard does not finalize packing. No production business
method manually commits.

Schema-versioned snapshots preserve original products, identities, quantities,
parcel/package and weight results, photographs, approvals, policy, shipment and
customer identifiers, personnel and timestamps. Completed records and protected
attachments reject ordinary writes/deletion, including import/RPC and ordinary
privileged ORM calls. Reasoned manager amendments append separately. Later
tracking updates preserve original facts; manual amendments are identified and
carrier origin is never inferred from a field write.

Application controls and checksums are not legal-grade immutable storage and
cannot prevent privileged database/filesystem administrators from changing data.
External carrier effects cannot be rolled back by PostgreSQL; additional
connectors require separate integration acceptance.

## Workspaces, reports and security

Packing Proof provides the station, Packed Shipments, Evidence Library and a
filtered, paginated Audit Timeline. Standard delivery forms show status and
authorized navigation while retaining native validation. Private thumbnails and
previews require session, delivery, attachment and company authorization.

The A4 Packing & Shipment Evidence Report uses completed historical facts,
specific approved exceptions and secure photographs. Later tracking amendments
appear separately. DRAFT - PACKING REVIEW is clearly distinguished from FINAL
SHIPMENT EVIDENCE. Final reports require completed stock and a completed snapshot.
Reports are not publicly cached or automatically sent.

Direct dependencies are stock, sale_stock, delivery, stock_delivery, mail and
web, all Community modules. Installed Odoo 20 uses stock.package, move/detail
uom_id and quantity, carrier_id / carrier_tracking_ref and report group_ids.
Older APIs are not assumed. No core/vendor/third-party source is modified.

Reusable tests are under tests/. Actual logs, disposable fixture runners, PDFs,
raster pages, screenshots, measured timings and upgrade preservation checks are
under .test/. Retained failed attempts are diagnostic history, not passes.
Prior phase architecture and evidence remain in their development reports.

Hardware scales, CCTV/video, AI recognition, marketplace connectors, customer
portals, carrier label purchasing, refunds, blockchain/legal certification,
Apps Store HTML and a customer ZIP are outside this implementation phase.
