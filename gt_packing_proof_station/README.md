# Packing Proof Station — Phase 1 foundation

Publisher: Golok Technology. Odoo 20 Community. Technical name: gt_packing_proof_station.
Price USD 129; OPL-1. This foundation does not block delivery completion or provide an operational packing station.

## Dependencies and verified installation
The inspected local source is C:/PycharmProjects/odoo20/odoo-20.0, release 20.0 final.
stock supplies deliveries, moves, lots and stock.package. sale_stock preserves the sales shipment integration surface; delivery supplies carrier integration; mail and web support the standard backend. All are Community modules; no Enterprise module is declared. LGPL dependencies remain separately licensed. No vendor source was changed.
Manifest category Inventory/Inventory follows the requested specification; installed stock uses Supply Chain/Inventory. live_test_url is the supported manifest demo link; its mailto URL identifies the module and requests the specified demo subject. Client email-handler behavior is external to Odoo.

## Relationships and lifecycle
Station and policy belong to a company and outgoing operation. Session belongs to one delivery and station; each revision references its predecessor. Partial unique PostgreSQL indexes prevent multiple current sessions and multiple active policies. Session references are company-unique UUID references. Creation locks the delivery row and derives actor, timestamp, company, policy and snapshots on the server.
Sessions start in draft. Later lifecycle states are reserved: packing, review, verified, completed, cancelled, superseded. No transitions are available in Phase 1. Audit writes and deletion are denied, including for completed and superseded records. No context bypass exists.
Requirement lines represent demand; separate allocations divide one requirement among parcels. Summaries count lines, never add unlike units. Product barcode snapshots are variant-level. Odoo 20 move and detail units use uom_id; native UoM conversion is _compute_quantity. This installed version has a relative UoM hierarchy rather than category_id. Tracking is False, lot or serial; false is represented as none in the historical snapshot. Conversion/allocation workflows remain prerequisites, not operational claims.

## Access strategy
Operator implies internal user only, not stock privileges. Supervisor implies operator; manager implies supervisor. Manager can configure stations and policies; operators can read configuration and create assigned draft sessions at authorized stations. Audit children are read-only for every role. Successful scans and approvals cannot be created through ORM/RPC/import. No broad sudo is used.
Odoo 20 uses ir.access records with operation and domain, replacing older ACL/rule models. Company restrictions have no group; role permissions are additive. Audit parent access domains preserve underlying delivery access, including additional stock restrictions. Supervisors review company-authorized records. No role grants stock rights.

## Policy and weight contract
No policy is active by default. Even an active policy only records configuration during Phase 1. Absolute tolerance is the configured kg; percentage tolerance is expected total kg multiplied by percent/100. Future comparison must round expected, actual and tolerance HALF-UP to 0.001 kg and accept absolute difference <= tolerance. Zero expected weight yields no percentage variance; unknown product weight must yield unknown status. No item, quantity or traceability override is permitted. Missing weight is distinct from measured zero. Weight verification calculations are not yet exposed.

## Evidence storage
Evidence reserves exclusively owned private ir.attachment storage (res_model gt.packing.evidence, res_id evidence ID, same company). Public attachments and tokens are forbidden. All direct attachment mutation/creation targeting this model is blocked. Capture/upload services are intentionally unavailable until Phase 3. JPEG, PNG, WebP, maximum 10 MiB; Phase 3 must decode content, validate signatures and pixel limits, hash actual bytes with SHA-256, and create attachment and evidence atomically under explicit authorization. Checksums are integrity aids, not legal tamper-proof storage. Shipping labels must never have public URLs.

## Phase 4 integration plan
Verified extension points in stock/models/stock_picking.py: button_validate, _action_done, _create_backorder_picking and _create_backorder; stock.move._action_done handles inventory completion. No hooks are overridden now. Enforce at the final picking completion boundary, also covering wizard/backorder paths, after re-reading locked actual move lines. Compare product, normalized quantity, lot/serial, source and destination package, and canceled moves with an approved snapshot before inventory updates. Lock and validate the same records transactionally; unrelated pickings remain untouched. Backorders receive separate sessions. Snapshot facts currently include demand, actual quantities, units, lots and package identities. Future invalidation must additionally cover policy facts, carrier tracking and exception fingerprints. No generic bypass context flag is permitted.

## Tests
Use only a disposable database. Example from the Odoo source directory:

    ../../.venv/Scripts/python.exe odoo-bin -c odoo.conf -d gt_pps_disposable -i gt_packing_proof_station --without-demo=all --test-enable --test-tags=/gt_packing_proof_station --stop-after-init

For upgrades replace -i with -u on the same disposable database. Local evidence and scripts are under .test/. Python/XML validation: run .test/validate.py from the addon directory with the project virtual environment. Never use a customer database.

## Limitations and next steps
Phase 1 is incomplete until all T01–T28 requirements have substantial executable coverage, including independent committed concurrency fixtures, populated upgrade preservation, child integrity and evidence protections, actual import/RPC boundaries and ordinary delivery completion regression. Current child models are deliberately inaccessible for creation; future trusted services must lock requirements before allocating and derive verified totals from accepted events. No camera, scan, approval, PDF, dashboard, delivery enforcement or customer portal is implemented. Do not deploy this foundation as packing protection.
