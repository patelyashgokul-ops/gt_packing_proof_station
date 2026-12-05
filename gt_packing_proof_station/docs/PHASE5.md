# Packing Proof Station: management analytics and customer guide

Golok Technology · `gt_packing_proof_station` · Odoo 20 Community · USD 129 · OPL-1.
Support: patelyash.gokul@gmail.com.

## Installation and first configuration

Place this addon on the configured custom addons path of an Odoo 20 Community
server, restart the server, update the Apps list, and install Packing Proof
Station. Back up the database and its matching filestore before upgrading an
existing installation. Direct dependencies are `stock`, `sale_stock`, `delivery`,
`stock_delivery`, `mail`, and `web`. No Enterprise addon, external chart CDN,
spreadsheet library, carrier account, or scale driver is required.

Assign native Inventory access separately from Packing Operator, Packing
Supervisor, or Packing Manager. A packing role grants no standard stock rights.
Managers configure workstations with a company, warehouse, outgoing operations,
and authorized users. Configure an outgoing packing policy for the same company
and operation. Active makes configuration available; Delivery Enforcement
separately requires verified packing before stock completion. Enforcement is
off by default. Do not enable requirements before configuring the operators.
An existing enforced policy needs a reasoned manager policy revision to change
its requirements; affected deliveries need a fresh packing revision.

## Operator workflow

Prepare a normal sales order and outgoing delivery using standard Odoo stock
operations. Packing verifies the actual intended shipped quantities, including
their UoMs, move details, lots, and serial identities. It does not substitute
sales demand for actual shipment quantities.

Open Packing Proof → Packing Station, choose an authorized workstation, find
the delivery by its reference, sales reference, customer, or available tracking
reference, and start/resume packing. Create/select a parcel and scan each product.
A USB/keyboard-wedge barcode scanner must type into the browser input and send
Enter. Ordinary keyboard entry also works. This is a browser workstation;
native mobile apps, scanner firmware and hardware scale integration are not
provided. Lot and serial entries must identify the exact assigned stock lot or
serial; a generic product scan does not verify an unidentified serial.

The remaining-products table and parcel allocation show what is still missing.
The same requirement can be distributed over parcels without duplicating its
verified total. Only empty parcels without history can be removed. Reasoned
reversals/transfers preserve original scan events. The UI asks for confirmation
before a scan correction. The scanner field regains focus after acknowledged
operations; duplicate keyboard submissions share the existing busy/idempotency
protection. Active parcel selection is retained in tab storage and checked
against server state on reload. An unacknowledged scan can be retried with its
original request UUID. Do not create a new request to retry an uncertain scan.

Complete Item Review, record the required parcel measurements and photographs,
resolve blockers, then complete Final Packing Verification. Verification does
not ship stock. Validate the standard delivery afterward. Changed delivery facts
invalidate the previous verification; an authorized fresh revision preserves
the old history and requires new proof. The dashboard provides navigation and
cannot bypass these services or validate stock.

## Weight and photographs

Expected weight is the sum of captured product weights, converted for actual
allocated quantities/UoMs, plus the applied packaging tare. Tolerance is either
an absolute kilogram tolerance or a percentage of expected weight, as configured.
Inputs support kg, g and lb and are normalized to kilograms. Missing product
weights are unknown, not zero. Manual measurements do not independently establish
scale calibration or physical package contents. Corrections need reasons and
invalidate affected prior approvals. Approved variances remain exceptions.

Each nonempty parcel independently needs the photo categories in its captured
policy: Open Box, Sealed Parcel and/or Shipping Label. Damage/Other photographs
are optional and do not increase required-category completeness. Supported
uploads are valid single-frame JPEG, PNG or WebP, up to 10 MiB and 25 million
pixels. Duplicate photo bytes cannot satisfy two categories in the same parcel.
Photo replacement preserves the old photo as superseded. A bounded thumbnail is
used for private previews; original images are not returned in dashboard data.

Managers may approve only eligible policy-permitted weight or missing-photo
exceptions, with a meaningful reason and current facts. Default policy prevents
self-approval. Incorrect items, quantities, lot/serial identities and stale
deliveries are hard failures and cannot be approved away. An approved missing
photo is still missing; it is not collected evidence.

## Partial deliveries, backorders, returns and final evidence

For a demand of ten and actual shipment of six, pack six. Standard Odoo creates
the remaining backorder for four. It needs its own packing session, allocations,
weight/photo proof and approvals. Opening a backorder wizard does not finalize
evidence. Returns and replacement shipments remain independent standard stock
operations. Logical evidence parcels are not silently turned into native stock
packages; linked native packages must match actual stock contents.

Successful standard completion and the database-unique immutable shipment
snapshot share one transaction. Failed stock completion creates no final proof.
The snapshot preserves captured names, quantities, identities, policies, weights,
photo references/checksums, approval facts and personnel. Later tracking
amendments append separately; tracking is absent when no reference was recorded.
Packed Shipments, Evidence Library and Audit Timeline support later review.

Print Final Evidence Report from completed evidence, or a clearly labelled draft
review report for an incomplete session. PDF generation requires wkhtmltopdf and
a reachable Odoo report URL. PDFs use historical shipment facts and private
thumbnails. Image authenticity, customer receipt, independent delivery accuracy,
legal admissibility and tamper-proof administrator access are not certified.

## Dashboard definitions

Packing Proof → Dashboard requires Packing Manager and native Inventory access.
All searches/grouped queries run under the caller's access permissions. Native
parent access rules continue to protect linked sessions, deliveries and evidence.
An operator cannot use the management service or the operator reporting model.

| Indicator | Business definition |
|---|---|
| Pending Deliveries — live | Enforced eligible internal-to-customer outgoing deliveries, not done/cancelled, without a current packing session. A station limits eligible operations; an operator filter excludes these unassigned deliveries. |
| In Packing — live | Current draft/packing sessions on incomplete, uncancelled deliveries. |
| Awaiting Review — live | Current review-state sessions awaiting item, exception or final review. |
| Verified Shipments — live | Current verified sessions whose standard delivery has not completed. |
| Completed Shipments — period | One authoritative shipment snapshot per delivery completed within the selected period. Parcels and superseded sessions do not add shipments. |
| Open Exceptions — live | Current-session unresolved open/under-review/rejected issues. Resolved/superseded issues and historical rejected attempts are not open failures. |
| Pending Manager Approvals — live | Current, policy-eligible exceptions explicitly in under-review state. Merely eligible open issues are excluded. |
| Weight Mismatches — live | Nonempty current parcels with a current measured mismatch without a valid specific approval. Superseded measurements do not count. |
| Missing Evidence — live | Nonempty current parcels lacking any mandatory category, including approved omissions. |
| Packing Accuracy Rate — period | Completed shipments without a recorded packing rejection/correction in any revision, divided by completed shipments. Recorded rejected scans/review decisions, scan reversals/transfers, reasoned reweigh corrections, photo replacements, reopened verification, failed item-review/missing-quantity and stale-delivery incidents reduce this rate. Initial measurements and ordinary pending photo collection do not. This is not independently verified customer delivery accuracy. |
| Average Packing Duration — period | Mean elapsed minutes from start to final verification among completed shipments with valid nonnegative timestamps. Interruptions and review delays are included; this is not labor time. |
| Approved Exception Rate — period | Completed shipments with at least one approved exception, divided by completed shipments. |

An empty percentage or duration denominator displays N/A. No shipments does not
mean 100%. Current workflow categories are exclusive. Completed historical
shipments are displayed separately; the workflow is not a conversion funnel.

Company, warehouse, station, outgoing operation, session-owner and date filters
are validated on the server. Company choices are restricted to activated allowed
companies. Warehouse/station/operation combinations must agree. Operator choices
come from accessible sessions in scope. Last 7/30 Days include today. Today,
Yesterday, This Month, Last Month and inclusive custom ranges are supported.
Custom ranges are limited to 731 days. Local midnight boundaries use the
authenticated user's timezone and a UTC half-open interval, including DST.
Live queues ignore historical date selection. Filters persist per user/tab;
Reset clears them. Older asynchronous responses cannot replace newer results.

Activity charts use separate scales for shipment, parcel, rejected-scan and
approved-exception counts. Shipment timestamps are completion times; verified
nonempty parcels use final verification times in current verified/completed
sessions. Rejected scans use scan timestamps. Approved exceptions use their
recorded approval timestamps (one exception record, not every review operation).
Daily buckets are used up to 60 days and weekly buckets beyond that. Missing
calendar buckets are filled with actual zero accessible activity.

Live weight status uses only current verification facts. Passed/ Pending/
Mismatch/Exception Approved/Missing Weight/Not Required remain separate. Genuine
pass percentage is passed required parcels divided by all required nonempty
parcels; optional parcels are excluded and approvals are not passes. Measured,
invalidated and unmeasured counts are supplementary and may overlap status rows.

Evidence percentage is collected valid mandatory parcel/category pairs divided
by required parcel/category pairs. Each parcel is evaluated separately. Optional
and superseded photographs are excluded; approved omissions remain in the
denominator and are shown separately. Historical reports use captured policy and
photo references in completed snapshots, never later product/policy values.

Station rows use completion dates for shipment outcomes and their denominators,
scan dates for scan activity, and live scope for open exceptions. Fewer than 30
completed shipments is labelled insufficient activity. Rows are alphabetical,
not ranked by small-sample rates. The dashboard shows at most 100 station rows;
full history is available in Reporting.
First-pass verification additionally excludes all shipments containing approved
exceptions; an approved exception is never a genuine first-pass check.
Operator events distinguish the actual
actor from session ownership. Approvals are not credited to packing operators.
The report is not a complete employee productivity assessment.

Action Required shows genuine current issues and at most five examples per
category, with View All navigation. Recent shipments are limited to ten. Initial
dashboard responses contain deferred drill-down references, not long parcel ID
domains. Opening a drill-down reauthorizes and recomputes its filters; if the
identified result changed, the user is asked to refresh.

## Reports and exports

Reporting contains Packing Performance, Shipment Verification, Packing
Exceptions, Weight Analysis, Evidence Completeness and Operator Activity.
Completed shipment list/graph/pivot rows have one stable shipment identifier,
so Odoo record counts are shipment counts. Parcel counts, required/collected
photo-category counts, required/passed/missing/approved weight counts and approved
exception counts are additive. Percentages must be calculated from summed
numerators/denominators, never summed or averaged across shipments. Elapsed
minutes have no default additive measure. Only valid durations contribute to
dashboard averages. Invalid durations remain identifiable in the list.

Operator Activity is a read-only SQL event view with stable IDs, a manager-only
read ACL, global company isolation and native parent-session access rules. SQL
view access alone grants no data access. Sessions started/verified, completed
shipments by initiating owner, individual accepted/rejected scans, corrections,
measurements and photo uploads retain their true actor/date. Superseded uploads
and measurements remain upload/measurement activity, not current proof status.
Verification activity uses immutable audit events, including verifications later
reopened. The dashboard counts distinct sessions per actual verification actor
and selected period. The event report counts recorded actions, so repeated
verifications remain visible as separate events. Older sessions without Phase 4
audit events can expose only their retained last-verification timestamp; earlier
unrecorded history is not reconstructed.

Use standard Odoo list exports and pivot exports. Native Allow Export permission
is required separately; the addon does not grant it automatically. Export useful
summary fields instead of image binaries. Analytics models contain no raw image
binary or private attachment URL. Record and field access remain effective during
export. Exported shipment/customer/personnel documents may contain confidential
information and need appropriately controlled storage.

Estimated Potential Exposure is intentionally omitted. There is no sufficiently
reliable deduplicated, manager-reviewed loss-incident model in the existing scope;
rejected barcode counts are not financial losses or actual savings.

## Storage, backup, upgrades and troubleshooting

Original photos stay in private original attachments. Snapshots/audit JSON hold
references and facts, not full-resolution image copies. Expected storage growth
is driven mainly by the number and size of original photos and their bounded
thumbnails, plus append-only scan, weight, review and audit histories. Size your
backup/retention plan using actual shipment and photo volumes. Back up the
PostgreSQL database and matching filestore together, and test restoring both.
No automatic evidence deletion or unapproved retention policy is introduced.
Ordinary ORM users cannot delete completed evidence; privileged database or
filesystem administrators can still alter storage.

Phase 5 adds derived analytics columns and a SQL event view without rewriting
schema-version-1 snapshot content or its fingerprint. Odoo stored-field backfill
updates technical last-write metadata on snapshots; original captured facts and
audit actor/timestamps remain unchanged. Preserve old original fields/photo bytes
and validate fingerprints during upgrades. Indexes on company, completion date,
station and warehouse support the reporting patterns; existing uniqueness on
current sessions, request UUIDs and completed snapshots remains in force.

If no station appears, check its active flag, company, outgoing operations,
authorized users and native Inventory permission. If a delivery changed, create
a reasoned fresh revision and rescan; do not edit old evidence. If weight is
unavailable, correct product weights through the manager-controlled refresh or
use an eligible explicit exception; do not enter a fake zero. If photo upload
fails, check format, size, actual image validity and duplicate bytes. If analytics
is denied, check both manager and Inventory roles and selected companies. If a
saved scope becomes unauthorized, Reset filters. If PDF rendering fails, check
wkhtmltopdf, the report URL and private asset access; successful HTML alone does
not verify a PDF. Additional stock/carrier extensions need separate integration
acceptance. External carrier side effects cannot be rolled back by PostgreSQL.

## Development evidence

Use the Phase 5 report in `.test/PHASE5_REPORT.md` for actual results, limitations
and the phase decision; feature descriptions above are not execution evidence.
Isolated runners: `.test/run_phase5.py install|target|suite|browser|upgrade|static`.
The runner accepts only its explicitly named disposable databases. The optional
`.test/p5_demo.py` fixture creates clearly identified fictional sales, stock,
packing and evidence through normal supported services. It is not manifest demo
data and never loads into production automatically. Generated sample images are
labelled demonstration inputs, not genuine shipment photographs.

The responsive/browser/PDF/performance runners and raw logs are under `.test/`.
Retained failed attempts are diagnostics. Performance observations describe their
actual workload and host conditions, including concurrent/suspended runs, and
are not promises of hardware throughput or mobile optimization.
