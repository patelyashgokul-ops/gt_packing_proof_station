# Phase 3: weight, photographs and controlled packing verification

This addon targets the installed Odoo 20 Community checkout. Delivery completion enforcement
is **inactive**. Packing verification never calls `button_validate`, `_action_done`, reservation,
backorder or carrier completion methods. Phase 4 must integrate the readiness service with every
native completion/wizard/backorder path while retaining native stock authorization.

## Weight evidence

Every accepted allocation contributes `quantity × snapshot quantity conversion factor × variant
unit weight in kilograms`. Zeroed compensation allocations and rejected scans contribute nothing.
Requirement quantities are converted from their shipment UoM to the variant's product UoM with
`_compute_quantity(..., round=False)`. Weights are per product UoM, never per sales demand.
The installed UoM tree uses `relative_uom_id`, `relative_factor` and `factor`.

The verified installed source defines `product.product.weight`, and
`product.template._get_weight_uom_id_from_ir_config_parameter()` reads `product.weight_in_lbs`:
`1` selects native pounds; otherwise kilograms. The returned native reference determines the unit.
Installed Odoo's ounce tree rounds one pound to 0.453592 kg. Packing source weights and manual
observations both use the exact SI conversion 0.45359237 kg/lb to avoid a false mismatch at zero
tolerance; native UoM records are never changed. The applied source conversion factor is snapshotted.
Snapshot JSON includes variant/reference/name, source value/unit, normalized unit kg,
quantity/product UoMs, conversion factor, timestamp and missing indicator. This Odoo float does
not distinguish an unconfigured zero from an explicit zero; **zero is treated as missing**.
Negative and nonfinite values are rejected when taking snapshots. Product master weights are never
updated from parcel measurements. Existing master changes never rewrite captured weights.

A station manager can refresh corrected product weights with a reason while packing/reviewing.
Changed snapshots move to each line's snapshot history; affected parcel calculations and approvals
become stale. Unchanged products retain their snapshots. Recalculate retains the last manual
measurement and its original actor/time and appends a new evaluation; it does not claim a reweigh.
For changed shipment identity/UoM/quantity use the existing superseding session revision and rescan.
To apply a changed policy, an authorized supervisor cancels the incomplete session with a reason,
then starts a new linked revision. Reopen verified sessions first. Old revisions remain protected.

Tare precedence: authorized manual override, otherwise linked native `stock.package.package_type_id`
`base_weight`, otherwise the session policy default. Native tare is converted with the same native
weight unit API. Tare initializes once and is snapshotted; later native master changes do not rewrite
it. Logical parcel creation never creates native packages. The same tare is added exactly once.
Manual tare requires both policy permission and supervisor role, with a reason and old/new history.

Operators explicitly enter manual kg/g/lb observations. A gram is 0.001 kg; a pound is exactly
0.45359237 kg. Values must be positive and finite; zero, booleans, malformed input and unsupported
units fail. Absence is separate from a numeric value. Original input/unit, authenticated operator,
server timestamp, predecessor and correction reason are retained in immutable weight revisions.

Decimal arithmetic compares canonical values without display rounding or extra tolerance allowances.
Percentage mode compares `abs(actual − expected) × 100 <= expected × tolerance`; absolute mode
compares `abs(actual − expected) <= tolerance_kg`. Boundaries are inclusive. Variance is computed only
for positive expected weight. Zero expected never passes. Odoo 20 `digits=0` numeric audit fields
retain every significant canonical float digit; `min_display_digits=9` controls minimum display
precision without rounding cache or storage. Decimal comparisons use the canonical float's string
representation, never display values. A measurement just outside tolerance stays outside after
recalculation. Missing snapshots produce Missing Product Weight,
never Passed, even if the known subtotal happens to match. Old records preserve all numeric outcomes,
applied tolerance, input snapshot and SHA-256 fingerprint. Only a current fingerprint can satisfy readiness.

## Photograph handling and privacy

The station offers mandatory file upload, selected-image preview and native browser `capture`
file selection where supported. Camera availability and permission remain browser/device decisions;
ordinary upload is always available. No external service, video or hardware integration is used.
Images are scoped to a nonempty parcel and one category. Open box, sealed parcel and shipping label
requirements are independent per parcel. Damage/other are optional. A repeated SHA-256 within a
parcel is rejected with an actionable duplicate message; it is a verification concern, not evidence
of fraud. Use independently selected photographs for separate required categories.

JPEG and PNG work with the installed Pillow. Odoo preloads only a minimal Pillow format registry;
the addon explicitly registers the existing WebP plugin when its codec is available. No plugins for
unsupported formats are loaded by this service. Animated/multipage images, HTML, SVG, executables,
corrupt data, mismatched claimed MIME, >10 MiB decoded content, >25 million pixels, or a dimension
above 16,000 pixels are rejected server-side. Encoded size is checked before decoding; Pillow bomb
warnings become errors; verification and full decoding are both performed. No new library is needed.

Stored filenames are bounded ASCII basenames with the validated image format's extension, never
filesystem paths or an executable/HTML download extension. The original filename is
retained as text. Original validated bytes are stored with supported `image_no_postprocess=True`
to avoid Odoo's normal image resizing. EXIF/metadata are retained in those private original bytes.
A separate JPEG thumbnail (maximum 320 × 320) is generated with Pillow for previews; it is explicitly
a transformed preview, not the uploaded original. SHA-256 covers actual original stored bytes;
the model validates byte count, content and private attachment ownership before returning.

Creation/linking runs within a database savepoint in one business transaction. Failure cannot leave
an evidence record or orphan attachment relationship. Odoo's normal filestore GC handles rolled-back
physical files. Replacement requires current parcel/category identity and a reason; it creates a
new record and attachment, marks the predecessor inactive and preserves history. Archived records
can be viewed with `active_test=False` and linked predecessors; they do not satisfy current categories.

`ir.attachment` uses `res_model='gt.packing.evidence'` and the exact evidence record ID, correct
company, no public flag and no token. Standard attachment ACLs recursively check evidence, session
and native picking access. Both metadata and binary content inherit company and stock restrictions.
Direct attachment creation/reassignment/write/unlink/token generation are prohibited for this owner.
The custom `ir.binary._find_record` extension requires authenticated record access on standard
content, image and preview routes even when a token is supplied. A supported controller extension
also rejects unauthorized image requests before native placeholder handling and enforces private,
no-store cache headers, including when an arbitrary token or immutable URL query is supplied.
This closes native binary-route token and shared-cache paths for protected packing evidence.
Thumbnails use a private non-attachment BinaryBytes
field under the same evidence ACL. Guessed IDs do not grant access.

Checksums and append-only application permissions aid integrity review. They do not establish
physical authenticity, camera capture time, legal-grade tamper proofing or protection from a database
administrator. Sample test photographs are generated fixtures, never genuine shipment photographs.

## Exceptions and approvals

Hard quantities, identities, tracking, company, allocation and stale shipment failures cannot be
approved. Rejected historical attempts remain diagnostic and resolved; they do not poison a corrected
shipment. Weight mismatch, missing product weights and exact missing photo categories are policy
exceptions. Current facts are fingerprinted; repeated evaluation reuses the current exception.
Changed facts supersede stale issues; corrected facts resolve them. Old approval metadata is retained.
Hard issue snapshots retain expected/actual quantities, product/lot identities, parcel/allocation
identities and source shipment fingerprints; stale-delivery issues also retain both native snapshots.
Hard review requests and supervisor returns are supported, but never permit approval or readiness.
Routine hard-fact revisions preserve audit history without flooding chatter; approved exceptions
becoming obsolete, rejection and explicit correction requests receive appropriate internal notes.

Operators request review. Supervisors return for correction. Managers approve/reject only specific
eligible exceptions with a meaningful reason and current input fingerprint. Every action authorizes
native picking/session/company/station access under locks. Successful item review is required before
approval. Policy permission is snapshotted. Configured separation of duties denies approval by the
session operator, measurement actor or detecting actor. No blanket approval or frontend state trust.
Hard failures can be requested and returned for correction; these review transitions never waive
integrity or make them approvable. Required reasons must be real text, not coerced booleans or numbers.
Canonical measurements that underflow to zero or yield nonfinite calculations are rejected before
an audit result is created.

Approval snapshots capture session/revision/parcel, policy, allocation/product/lot/quantity facts,
the immutable weight record and numeric measurement facts, relevant category/evidence set, reason,
actor and time. Contents, tare, measurement, relevant evidence/snapshot changes invalidate matching
approvals. Adding a photo does not invalidate a separate weight approval. Photo approvals bind the
active parcel evidence set, so replacement invalidates those approvals. Approvals never turn missing
photos into uploaded photos or weight mismatches into Passed.

The Exceptions workspace has company, warehouse, station, operator, type, severity, date and lifecycle
filters. Its read-only form exposes facts, applied policy, weight history and decisions. A transient
review wizard submits only a decision/reason plus reviewed fingerprint to the secured service.
The station provides the same current review actions and secure parcel photographs.
Review requests create at most one owned standard mail activity on the native delivery, assigned
only to an authorized same-company stock/packing manager at the station. Obsolete activities are
completed on resolution, supersession or decision. Rejected/invalidated issues and reopened verification
are recorded in internal delivery chatter without photograph attachments. Audit histories preserve all
decisions. No external messaging or photo emailing is implemented.

## Readiness and lifecycle

`evaluate_readiness()` authorizes and locks, synchronizes current policy exceptions and returns
structured blockers, weight checks, missing category/parcel pairs, open exceptions, approved count,
invalidated approvals and stale snapshot status. `_readiness()` evaluates authoritative current
records without mutating them and is used for the station summary. It checks delivery eligibility,
station/company/warehouse, the native shipment fingerprint, every accepted quantity/identity,
current weight calculation, category completeness and specific approvals, plus unresolved hard issues.
Empty parcels do not acquire fake weight results or photo completeness.

Packing → Review uses the existing item review. Review → Packing enables corrections and clears
item review. Review → Verified requires readiness and stores authenticated actor/time/final fingerprint.
A blocked attempt returns actionable errors and commits detected exceptions rather than raising and
rolling away its audit. Verified is distinct from Completed. Authorized reopening requires a reason,
clears final verification and is audited. All proof mutations reject verified, cancelled, superseded
and completed states. A subsequent changed native shipment is reported stale; Phase 4 must enforce
current readiness at stock completion, regardless of a stored Verified label.

Every mutation reuses picking → stock moves by ID → stock details by ID → session lock order.
Transactional lock-version writes force REPEATABLE READ conflicts to retry the whole transaction;
inputs and access are reread under locks. Native RPC retries serialization conflicts. ORM consumers
must retry their full transaction. Services never commit. Duplicate current manager approval is
idempotent; repeated measurements are meaningful revisions and require reasons. Evidence duplicates
return a validation error without creating another relationship.

See `.test/PHASE3_REPORT.md`, `.test/PHASE3_TRACEABILITY.md` and captured logs for actual execution
results, limitations and the phase decision. Static checks do not substitute for HTTP, browser,
multi-company, concurrency, fresh-install or upgrade checks.

## Reproducible validation

From the addon directory, use `C:/PycharmProjects/odoo20/.venv/Scripts/python.exe` to run
`.test/run_phase3.py` with the following modes:

| Mode | Scope |
|---|---|
| install | Initial empty `gt_pps_phase3_20261204` installation |
| fresh | Independent initial empty `gt_pps_phase3_clean_20261204` installation |
| target / focus / weight | Targeted native tests; weight includes exact pound and fractional allocation cases |
| suite | Full backend addon regression, including HTTP and multi-company tests |
| final-check | Phase 3 and existing session lifecycle regression after final lifecycle changes |
| browser | All six native browser tests; acceptance fails on skipped or undiscovered tests |
| concurrency | Sixteen committed independent-cursor races on the clean database |
| ui-demo | Real two-parcel Playwright demonstration on the clean database, using generated sample images |
| environment | Read-only installed schema, Community, unit, image codec and isolation checks |
| preserve | Commit sample proof and record all audit-row/image hashes on the clean database |
| upgrade-clean | Upgrade that populated clean database |
| verify | Compare audit-row and stored-image hashes after the upgrade |
| static | Python/XML/manifest checks; also run `node --check static/src/station.js` |

Install commands do not drop databases. The fresh-install evidence records their original empty
database runs. Browser automation uses the installed headless Microsoft Edge and native Odoo
HttpCase; camera hardware is not certified. Race fixtures and preservation fixtures commit only
to the named disposable test databases. Business methods never commit partial transactions.
