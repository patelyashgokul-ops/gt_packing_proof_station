# Packing Proof Station

Golok Technology · Odoo 20 Community · Version 20.0.1.0.0 · USD 129 · OPL-1.
Support and demonstration requests: patelyash.gokul@gmail.com.

## Product overview

Check intended shipment items before dispatch, compare parcel weights and retain
shipment-linked photographs. Controlled exceptions and a final evidence report
help warehouse teams investigate packing mistakes and customer disputes.
Standard delivery records remain authoritative for inventory; a packing session
adds item checks, logical parcels, measurements and evidence to that workflow.

## Installation

Back up the database and matching filestore before installation or upgrade.
Extract the addon so `gt_packing_proof_station/__manifest__.py` is directly under
a configured addons directory. Restart Odoo, update the Apps list and install
Packing Proof Station. Use Odoo 20 Community; Enterprise is not required.
Dependencies: stock, sale_stock, delivery, stock_delivery, mail and web.
Odoo's supported Python dependencies, PostgreSQL and a configured wkhtmltopdf
installation are required; PDF rendering must be able to reach the Odoo report URL.
No extra application JavaScript library, external service or activation key is used.

Installation does not enforce packing on existing operations by default and does
not automatically load the development demonstration records. Configure a test
outgoing operation and run a sample shipment before enabling production enforcement.

## Configuration and roles

Native Inventory permissions are assigned separately from packing roles.
Packing Operators pack at authorized stations; Supervisors can review packing
records and perform permitted corrections; Packing Managers configure stations,
policies and authorized exception decisions. A packing role alone grants no
standard stock rights. Management analytics requires manager and Inventory access.
Standard Odoo export permission is additionally required for exports.

Create a station with its company, warehouse, code, outgoing operations and
authorized users. Create an active packing policy for the same company and
outgoing operation. Configure item verification, manual quantity entry if desired,
required weight checking, product weights, default packaging tare, optional tare
override, kilogram or percentage tolerance and required photograph categories.
Enable only the explicitly permitted weight or missing-photo exception approvals.
Self-approval is prohibited by default. Missing/wrong/excess items, incorrect
lot/serial identities and stale shipments always require correction.

Activate Delivery Enforcement after setup. Active policy and enforcement are
separate controls. An enforced policy is changed through a reasoned requirement
revision; affected sessions need fresh proof. Configure each company independently.

## Daily workflow

1. Prepare and reserve an outgoing delivery using standard sales and Inventory.
   Set the quantities actually intended for this shipment and assigned lots/serials.
2. Open Packing Proof → Packing Station, select an authorized station and search
   by delivery reference, sales reference, customer or recorded tracking reference.
3. Start or resume the session. Create and select a logical parcel.
4. Scan the product barcode into the scanner field and submit with Enter.
   Supported USB scanners act as keyboard input. For tracked products, enter the
   exact intended lot or serial. Scan each legitimate unit separately.
5. Check required, verified and remaining quantities. Unknown, unrelated and
   excessive scans are rejected and retained in history. A retried request must
   retain its UUID; a new physical scan is a new request.
6. Reverse an incorrect accepted scan or transfer an allocation using a meaningful
   correction reason. Original events remain in history. Only empty parcels
   without history can be removed.
7. Complete item review. Record each parcel's actual weight manually in kg, g or
   lb. Expected weight equals allocated product weight plus packaging tare.
8. Upload valid Open Box, Sealed Parcel and Shipping Label photographs as required
   per parcel. Damage/Other categories are optional. Preview the evidence.
9. Correct blockers or request independent manager review for policy-permitted
   exceptions. An approval remains an exception; it never becomes a normal pass.
10. Complete Final Packing Verification, then validate the standard delivery.
    Verification alone does not move stock. Review the completed shipment evidence.

Use the file chooser when browser camera capture is unavailable. Camera support
depends on the device, HTTPS/browser security and user permissions. Uploads accept
valid single-frame JPEG, PNG or WebP up to 10 MiB and 25 million pixels. Different
required categories in a parcel cannot be satisfied with duplicate image bytes.
Replacement preserves the superseded image and requires a reason.

## Advanced workflows

Allocate a delivery across multiple logical parcels; all parcel quantities must
reconcile to intended stock detail quantities. Each nonempty parcel independently
requires weight and photographs under its captured policy. Logical parcels do
not automatically modify native Inventory packages. A linked native package must
match actual stock contents.

For demand 10 with a first shipment of 6, pack and verify 6. Complete Odoo's normal
backorder confirmation to create the remaining 4. Start a separate packing session
on that backorder; the first shipment's proof cannot satisfy it. A confirmation
wizard is not shipment completion. Returns remain standard independent operations.

Changing intended quantities, identities or relevant delivery facts makes prior
proof stale. Create a reasoned new packing revision and collect fresh verification;
old revisions remain available. Weight/photo corrections invalidate affected
approvals. Managers review the currently displayed exception facts and provide a
specific reason. Hard item-integrity failures cannot be approved.

Successful native stock completion captures historical quantities, products,
lots/serials, parcels, policies, measurements, photograph references/checksums,
approvals and personnel. Ordinary application operations cannot edit completed
evidence. Tracking updates preserve the initial reference and append history.
Use a reasoned manager amendment where appropriate; a manually entered tracking
reference does not establish that a carrier issued it.

## Dashboard, reports and exports

The management dashboard shows pending deliveries, packing/review/verified queues,
completed shipments, open exceptions, pending approvals, weight mismatches and
missing evidence. Live queues ignore historical date selections. Historical
metrics use unique completed shipments in the user's local date interval.
Superseded sessions and parcel counts do not multiply completed shipments.

Packing Accuracy is the share of completed shipments without recorded packing
rejection/correction incidents, not independently confirmed customer accuracy.
Packing Duration is elapsed start-to-final-verification time, including waits.
Approved Exception Rate counts completed shipments with captured approvals.
Empty denominators show N/A. Approved variances are not genuine weight passes;
approved missing photos remain absent. No financial-savings metric is promised.

Filter by authorized company, warehouse, station, operation, session owner and
date. Drilldowns recheck access. Reporting includes Packing Performance,
Shipment Verification, Packing Exceptions, Weight Analysis, Evidence Completeness
and Operator Activity; graph/pivot views appear where meaningful. Operator activity
records the actual actor, which may differ from the session owner. See
[detailed metric definitions](PHASE5.md) for exact denominators and timezone rules.

Authorized users may export accessible summary records with standard Odoo export
permission. Exports can contain customer/shipping information: store them securely.
Private evidence originals and thumbnails are not dashboard payloads.

Print the final Packing & Shipment Evidence Report from a completed shipment.
It contains captured shipment/customer references, products and tracked identities,
parcel contents, expected/actual/tare/tolerance values, outcome, photos, explicit
approved exceptions, personnel and evidence fingerprint. Later tracking amendments
appear separately. Incomplete sessions print a clearly labelled draft review.

## Troubleshooting

| Problem | What to check |
|---|---|
| Delivery unavailable | Active station authorization, company, warehouse, outgoing operation, policy and native delivery access; delivery must be eligible and incomplete. |
| Unknown barcode | Exact product variant barcode and scanner keyboard layout; preserve leading zeroes. |
| Wrong product | Scan the product required by the selected delivery; rejected scans allocate nothing. |
| Excess quantity | Check remaining quantities and selected parcel; reverse a mistaken accepted scan with a reason. |
| Missing lot/serial | Assign intended tracked identities in Inventory, then enter the exact assigned identity. |
| Missing product weight | Maintain a positive product weight and use authorized weight refresh/revision; unknown is not zero. |
| Weight mismatch | Recheck contents, units, tare and actual measurement; correct with reason or request policy-permitted review. |
| Camera unavailable | Allow camera permission if supported; use an existing photograph through file upload. |
| Upload failed | Check format, size, pixel limit, connection and access; avoid duplicate bytes across required categories. |
| Missing evidence | Upload every required category separately for every nonempty parcel. |
| Approval required | Request review; an independent authorized manager must decide on current facts with a reason. |
| Validation blocked | Open packing blockers; finish items, weights, photos and permitted decisions, then final verification. |
| Stale session | Check changed quantities/identities/policy; create a reasoned fresh packing revision. |
| Report denied | Check packing and Inventory roles, company/station/delivery access and final completion state. |
| PDF unavailable | Administrator should verify wkhtmltopdf, report URL connectivity and server logs. |

## Security, privacy and maintenance

Photos are private attachments scoped to authorized records and companies.
Sensitive shipping labels can contain names, addresses and tracking references.
Limit roles and company permissions, use HTTPS and protect downloaded reports and
exports. No external marketplace or analytics service receives evidence from this
addon. Application checks do not stop privileged database/filesystem administrators
from altering stored data, and are not legal-grade immutable storage.

Back up the database and matching filestore together; restore-test both. Storage
grows with original photographs, thumbnails and append-only history. Customers
must define retention, lawful access and deletion requirements. No automatic
retention deletion is included. Do not uninstall on a business database without
a tested backup and a separate evidence-preservation plan: module removal can
remove addon records/views and leave attachment retention requiring administrator
review; it does not constitute a supported archival/export procedure.

## Scope limitations

Manual weight entry only; no hardware scale integration. Keyboard-input scanners
only; no specific hardware certification. Camera behavior depends on browser
permissions. No CCTV, packing video, AI identification/authentication, marketplace
connectors, carrier label purchasing, customer evidence portal, automatic refunds
or chargebacks, blockchain or legal forensic certification is included.
Photographs and weight checks do not establish carrier handling, successful
delivery, physical contents independently or a guaranteed dispute outcome.
External stock/carrier customizations require their own integration verification.

## Support

Publisher: Golok Technology. Email: patelyash.gokul@gmail.com.
Include the addon/Odoo version, affected workflow, reproducible steps and a
redacted error message. Never send passwords, tokens or confidential shipment
photos by default. No response-time guarantee or refund policy is asserted here.
