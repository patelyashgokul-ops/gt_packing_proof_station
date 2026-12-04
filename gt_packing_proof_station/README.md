# Packing Proof Station

Golok Technology | gt_packing_proof_station | Odoo 20 Community | USD 129 | OPL-1

Phase 4 development adds a stock completion guard, completed shipment snapshots, append-only audit and tracking records, secure evidence workspaces and QWeb draft/final reports. **Delivery enforcement remains release-gated and cannot be enabled until all mandatory Phase 4 acceptance checks pass.** Active packing policies continue to support the Phase 3 station workflow.

Current architecture and limitations: [Phase 4 development documentation](docs/PHASE4.md).
Actual validation status: [.test/PHASE4_REPORT.md](.test/PHASE4_REPORT.md).
Requirements traceability: [.test/PHASE4_TRACEABILITY.md](.test/PHASE4_TRACEABILITY.md).

The sections below preserve the historical Phase 1 foundation contract. Statements that operational scanning or approval is unavailable describe Phase 1. Prior evidence remains in the Phase 1 and Phase 2 reports; the current contract is in the Phase 4 documentation above.

## Verified dependencies and APIs

The local source at C:/PycharmProjects/odoo20/odoo-20.0 identifies itself as 20.0 final. Direct dependencies are stock, sale_stock, delivery, stock_delivery, mail and web. stock owns inventory; sale_stock supplies sales/shipment integration; delivery owns carriers; stock_delivery is the Odoo 20 split integration supplying picking carrier_id and carrier_tracking_ref; mail and web supply the standard backend and attachment surfaces. These are Community modules with LGPL-compatible dependency licensing; no Enterprise source is required or modified. OPL-1 applies to this addon, not its dependencies.

Odoo 20 uses stock.package, move/detail uom_id and quantity, and move product_uom_qty for demand. Product tracking is False, lot or serial. UoMs use a relative_uom_id hierarchy rather than category_id. Native _compute_quantity is used, with HALF-UP rounding; unrelated unit roots are rejected explicitly. Product weight can be pounds: the native product weight-UoM getter and conversion normalize snapshots to kg, while missing weight returns None.

Security is defined through Odoo 20 ir.access(operation, domain, group_id), replacing the older separate ACL/rule models. Group-less restrictions apply globally. The manifest retains the requested Inventory/Inventory category; installed stock uses Supply Chain/Inventory. Supported live_test_url metadata opens the requested demo email with module identification; a configured client mail handler is required.

## Relationships and lifecycle

Company -> stations and outgoing policies -> delivery session revisions -> logical parcels, requirement lines, scan events, exceptions and private photo evidence. Separate allocations distribute one requirement among parcels. Verified quantities derive from allocations. Summaries count requirement lines, never add unlike units.

Session creation locks its delivery and derives reference, company, actor, timestamp, revision and policy/delivery snapshots. Unique database constraints protect references and revisions; partial unique indexes protect current sessions and active policies. A current session includes completed sessions; cancelled and superseded revisions remain historical. Snapshots use canonical JSON SHA-256 fingerprints and record demand, actual detail quantities, units, lots, packages, operation, recipient and carrier tracking. Delivery changes are detected against the stored snapshot.

Draft creation is the only exposed session operation. Later states are reserved: packing, review, verified, completed, cancelled, superseded. Direct audit writes and deletions are denied in every state, including for managers. There are no placeholder verification, completion, correction or approval actions. Trusted test fixtures deliberately bypass those public guards to exercise model constraints and historical protection; production provides no such bypass or context flag.

## Access strategy

Packing Operator implies only internal user; Supervisor implies Operator; Manager implies Supervisor. No packing role grants stock privileges. Operators read authorized stations and assigned audit records; supervisors review company-authorized sessions; managers configure stations and policies. All audit parents remain subject to native stock access, including extra delivery restrictions. Company restrictions apply to every persistent custom model. Model guards also protect ORM, import and RPC boundaries; hidden menus are not relied upon.

No policy is active by default. Active configuration does not enforce delivery protection in Phase 1; configuration forms state this explicitly. Item identity, quantity and lot/serial failures have no approval override. All exception approvals remain unavailable until a later controlled workflow.

## Weight and evidence contracts

Absolute tolerance is configured kg; percentage tolerance is expected total kg * percent / 100. Tolerance uses HALF-UP rounding to 0.001 kg. A later weight workflow must round expected and actual to the same precision and accept absolute difference <= tolerance. Zero expected weight has no percentage variance. Unknown product weight must yield unknown status, not zero. actual_weight_recorded distinguishes absent measurements from recorded zero.

Photo evidence reserves exclusively owned ir.attachment storage: same company, res_model gt.packing.evidence, res_id equal to the evidence record. Public attachments and access tokens are forbidden. Direct creation/reassignment/mutation/deletion of these attachments is blocked. Existing evidence validates actual SHA-256 content, byte size, filename, MIME type and private ownership. JPEG, PNG and WebP only, up to 10 MiB and 25 million pixels; Pillow checks the image structure. Authorized download uses native Odoo attachment/parent authorization. These integrity controls are not legal-grade tamper-proof storage.

The complete atomic capture/upload service is intentionally deferred to Phase 3. It must validate caller and parents before any narrowly elevated storage operation, derive actor/time/checksum on the server and avoid leaving unowned attachments. No public/customer evidence portal exists.

## Delivery enforcement plan for Phase 4

Verified stock hooks are picking.button_validate, picking._action_done, _create_backorder_picking, _create_backorder, and move._action_done. None is overridden now. Final enforcement belongs at the picking completion boundary, covering direct calls and wizard/backorder paths. Lock and re-read actual stock move lines immediately before inventory changes; compare product, normalized quantity, lot/serial, source/destination package and cancelled moves with the verified snapshot. Check policy and exception fingerprints against the session's captured facts; invalidate stale approvals when any relevant fact changes. Stock remains the only inventory ledger. Backorders receive separate sessions; unrelated pickings and valuation remain untouched.

## Development and tests

From the Odoo source directory, using only a new disposable database:

    ../.venv/Scripts/python.exe odoo-bin -c odoo.conf -d gt_pps_disposable -i gt_packing_proof_station --without-demo=all --test-enable --test-tags=/gt_packing_proof_station --stop-after-init

Use -u instead of -i to test upgrades. The installed test framework discovers foundation, security, multi-company, integrity and HTTP tests. Shared fixtures include two companies/warehouses, all roles, an unauthorized user, standard/variant/lot/serial products, known/missing weights and outgoing deliveries.

Run .test/validate.py from the addon directory with the project virtual environment for Python syntax and XML parsing. .test/integration.py is explicitly restricted to the named disposable database gt_pps_phase1_20261204; it commits independent fixtures, tests concurrent ORM creation and saves hashes of all nine populated foundation tables and actual evidence bytes. After a module upgrade, run it with --verify. .test/index_check.py independently tests the current-session partial index using a distinct revision. Fixtures intentionally remain in the disposable database for inspection. Logs, traceability and the Phase 1 report are under .test/. Never run these utilities against customer data.

## Phase 2 prerequisites and intentional limits

Implement controlled scan/allocation services next: validate parent access, lock requirements before aggregate changes, derive actor/time, retain exact lot/serial identity and compensate accepted events append-only. Reuse the fixture and security tests. There is no interactive scan UI, scale integration, camera capture, exception approval, delivery blocking, marketplace connector, customer portal, PDF report, dashboard, video or AI recognition. No release ZIP or Apps Store description page is included. This foundation must not be represented as operational packing enforcement.
