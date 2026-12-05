# Optional demonstration walkthrough

Use a new disposable Odoo 20 Community database. Do not load demonstration data
into a customer's business database. Installation itself creates no demo policies
or shipment history. Use fictional names and sample photographs clearly labelled
as demonstration inputs; they do not represent real shipped parcels.

Create Global Electronics Distribution with Central Fulfilment Warehouse and
North Distribution Warehouse. Configure PACK-01 and PACK-02 for Central and
PACK-03 for North. Give your own demonstration operator and independent manager
the appropriate packing and native Inventory roles. Choose your own credentials.
Configure each warehouse's outgoing policy with item verification, manual weight,
5% tolerance, default .100 kg tare and required Open Box, Sealed Parcel and
Shipping Label photographs. Permit manager tare override and the specific weight
and missing-photo approvals used by this demonstration. Enable enforcement only
on these demonstration outgoing operations.

## Products and stock

| Product | Unit weight kg | Example quantity on hand per warehouse |
|---|---:|---:|
| Wireless Headphones | .800 | 100 |
| Charging Cable | .100 | 100 |
| Power Bank | .300 | 100 |
| USB-C Adapter | .050 | 100 |
| Wireless Mouse | .150 | 100 |
| Laptop Stand | .700 | 100 |
| Bluetooth Speaker | .500 | 100 |

Give each variant a unique barcode. Record availability through standard
Inventory adjustments. For tracked examples, create a separate serial-tracked
Wireless Mouse variant and assign a real fictional serial in Inventory.

## Primary shipment WH/OUT/00052

Create a standard sales order for customer Global Electronics with one Wireless
Headphones, two Charging Cable and one Power Bank. Confirm and reserve the outgoing
delivery. In a disposable demonstration only, use WH/OUT/00052 as its reference.
Start packing at PACK-01 and create two logical parcels.

Allocate headphones plus both cables to Parcel 1. Have the manager record a
reasoned .200 kg tare override for its larger carton. Expected weight is
.800 + .100 × 2 + .200 = 1.200 kg. Record actual 1.190 kg: Passed at 5% tolerance.
Allocate Power Bank to Parcel 2 with .100 kg default tare. Expected weight is
.300 + .100 = .400 kg. Record .320 kg: Mismatch at 5% tolerance.
The mismatch is not a pass. Upload all required photographs to both parcels,
then correct the measurement or have the independent manager approve that specific
policy-permitted variance with a meaningful reason. Complete verification and
validate the standard delivery only after requirements are satisfied.

## Additional demonstration states

Create separate ordinary orders for each scenario so the dashboard has genuine
records: leave a delivery pending; start a session without scans; split scans
across two parcels; leave one item missing; omit a required photo; record a
mismatch; request/approve a specific exception; finish verification without stock
completion; then complete another delivery through standard validation.
Scan an unrelated Bluetooth Speaker and an excess unit to show rejected history
without changing accepted quantities. Verify an assigned serial, reject an
unrelated identity and attempt a duplicate serial scan.

For partial shipment, order 10 headphones, set actual first-shipment quantity 6,
pack/verify 6 and process Odoo's standard backorder confirmation. Confirm the
remaining delivery requires its own packing session for 4. Review its independent
history. Repeat one workflow from North/PACK-03 and use the dashboard's warehouse
filter. Never construct completed snapshots or approval records directly.

Open completed evidence, audit and tracking history, operational reports and the
final PDF. Confirm dashboard totals agree with the records you actually created.
Recorded packing accuracy describes rejection/correction history, not guaranteed
customer outcomes. Generated solid-color images in developer fixtures are
explicit synthetic inputs, not real packing photographs or marketing evidence.

## Developer reproduction

The development repository retains isolated runners under `.test/release/`.
`run_release.py` restricts installation/test databases to explicit disposable
names. `run_ui.py` creates ephemeral credentials internally and runs optional
normal-workflow fixtures, Edge browser capture, actual PDFs and local profiling.
Runners contain local environment paths and are excluded from customer packaging.
Reuse them only on the named disposable databases, with the installed local
Odoo/Python/PostgreSQL environment. Retained JSON/logs document actual generated
record IDs and metrics; initial counts change after later demonstration completion.
