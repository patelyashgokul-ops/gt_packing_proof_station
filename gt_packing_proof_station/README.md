# Packing Proof Station

Golok Technology · `gt_packing_proof_station` · Odoo 20 Community · 20.0.1.0.0
USD 129 · OPL-1. Support: patelyash.gokul@gmail.com.

Verify delivery items using barcodes, allocate contents across parcels, compare
manually recorded weights and collect photographic evidence before completing
configured outgoing deliveries. Controlled manager exceptions, a management
dashboard, operational reporting and shipment evidence PDFs support warehouse
review and dispute investigation.

Read the [customer guide](docs/USER_GUIDE.md) for installation, configuration,
roles, daily packing, corrections, tracked products, partial deliveries,
backorders, tracking amendments, reports, troubleshooting and privacy.
[Metric definitions](docs/PHASE5.md) explain dashboard denominators and filters.

## Installation and configuration

Install on Odoo 20 Community with stock, sale_stock, delivery, stock_delivery,
mail and web. Place the addon directly in your configured addons directory,
restart Odoo, update the Apps list and install. PDF generation also needs the
server's working wkhtmltopdf installation and reachable report URL.
No Enterprise module or external marketplace account is required.

Assign Inventory rights separately from Packing Operator, Supervisor or Manager.
Configure company-specific stations, authorized users and outgoing-operation
policies. Set product weights, packaging tare, tolerance, required photographs
and permitted exception rules. Delivery Enforcement is off by default; activate
it only after configuration and a test shipment. Demo loading is optional.

## Stock and evidence boundaries

Standard stock moves, reservations and quants remain authoritative. The addon
guards supported standard picking/move completion paths before native splitting
and quant updates. Covered direct detail completion and completed-state writes
are rejected. Caller context does not disable verification. Receipts, internal
transfers, returns and unconfigured outgoing operations retain standard behavior.
Dropshipping and external stock/carrier customizations need separate acceptance.

For demand 10 with shipment 6, pack 6; the backorder 4 requires its own session.
Changed quantities or tracked identities require a reasoned fresh revision.
Logical parcels do not silently alter native packages. Successful native
completion and the unique historical evidence snapshot share a transaction;
failed completion creates no final shipment proof.

Completed evidence preserves captured contents, weights, photographs/checksums,
policies, approvals and personnel. Tracking amendments append separately.
Application controls reject ordinary historical modification; they cannot stop
privileged database/filesystem administrators and are not legal-grade immutability.

## Scope and maintenance

Supported keyboard-input barcode scanners; manual actual weight entry; browser
camera/file uploads subject to device permissions. No hardware scale, CCTV/video,
AI recognition, marketplace connectors, customer portal, label purchasing,
automatic refunds/chargebacks or forensic certification is included.
Packing photos do not establish carrier handling or successful delivery.

Back up the database and matching filestore, restore-test them and define a
customer retention policy. Evidence storage grows over time. Back up and export
important evidence before uninstalling: uninstall removes addon evidence records
and is not an archival process. Support carries no invented response guarantee.

## Development and release status

Reusable tests remain in tests/. Prior architecture documents remain in docs/.
Disposable test runners, logs, actual screenshots/PDFs, acceptance traceability,
gate decisions and the final report are under `.test/release/` in the development
repository. These are not customer runtime dependencies. Final publication
requires approved publisher design and successful verification of the exact
complete customer ZIP; those requirements are not waived by passing source tests.
