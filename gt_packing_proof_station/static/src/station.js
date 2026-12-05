/** @odoo-module **/
import { Component, computed, onMounted, onPatched, onWillStart, onWillUnmount, proxy, signal, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { router } from "@web/core/browser/router";
import { _t } from "@web/core/l10n/translation";
import { user } from "@web/core/user";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";

export class PackingStation extends Component {
    static template = "gt_packing_proof_station.Station";
    props = useProps();
    input = signal.ref();
    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.dialog = useService("dialog");
        const protectPending = (event) => {
            if (this.state.busy || this.state.pending) { event.preventDefault(); event.returnValue = ""; }
        };
        onMounted(() => window.addEventListener("beforeunload", protectPending));
        onWillUnmount(() => window.removeEventListener("beforeunload", protectPending));
        this.state = proxy({ stations: [], station: "", query: "", results: [], session: null,
            parcel: "", barcode: "", lot: "", quantity: 1, busy: false, message: "", success: false,
            pending: null, parcelName: "", reason: "", destination: "", manualProduct: "",
            weight: "", weightUnit: "kg", tare: "", category: "open_box", photo: null, preview: "", notes: "", replaceId: "" });
        // OWL 3 t-model binds writable signals, while the ledger view uses a reactive proxy.
        this.formModels = Object.fromEntries([
            "station", "query", "parcel", "barcode", "lot", "quantity", "parcelName", "reason",
            "destination", "manualProduct", "weight", "weightUnit", "tare", "category", "notes", "replaceId",
        ].map((name) => [name, computed(() => this.state[name], {
            set: (value) => { this.state[name] = value; },
        })]));
        // OWL 3 signals hold DOM refs. Restore focus only after the disabled DOM has patched.
        this.focusAfterPatch = true;
        const restoreFocus = () => {
            if (this.focusAfterPatch && !this.state.busy && !this.state.pending && this.state.parcel &&
                this.state.session?.state === "packing" && !this.state.session.changed) {
                this.focusAfterPatch = false;
                this.focus();
            }
        };
        onMounted(restoreFocus);
        onPatched(restoreFocus);
        onWillStart(async () => {
            this.state.stations = await this.orm.call("gt.packing.session", "station_options", []);
            this.state.station = String(this.state.stations[0]?.id || "");
            const id = this.props.action.params?.session_id || Number(router.current.packing_session_id);
            if (id) {
                await this.run(async () => {
                    this.setSession(await this.call("station_state", [], id));
                    try {
                        const saved = JSON.parse(window.sessionStorage.getItem(this.pendingKey(id)) || "null");
                        if (saved?.session === id && Array.isArray(saved.args) && saved.args.length === 9) {
                            this.state.pending = saved;
                            this.state.message = _t("An unacknowledged request was restored. Retry the original request to obtain its server result.");
                        }
                    } catch { /* Server state remains authoritative if tab storage is unavailable. */ }
                });
            }
        });
    }
    async call(method, args = [], id = this.state.session?.id) {
        return this.orm.call("gt.packing.session", method, [[id], ...args]);
    }
    setSession(value) {
        if (this.state.session?.id !== value.id) {
            try { this.state.parcel = sessionStorage.getItem(`pps.parcel.${user.userId}.${value.id}`) || ""; } catch { /* Optional tab persistence. */ }
        }
        this.state.session = value;
        this.state.station = String(value.station_id);
        if (!value.parcels.some((p) => String(p.id) === this.state.parcel)) {
            this.state.parcel = String(value.parcels[0]?.id || "");
        }
        router.pushState({ packing_session_id: value.id });
    }
    selectParcel(event) {
        this.state.parcel = event.target.value;
        try { sessionStorage.setItem(`pps.parcel.${user.userId}.${this.state.session.id}`, this.state.parcel); } catch { /* Optional. */ }
        this.focusAfterPatch = true;
    }
    confirmCorrection(body) {
        return new Promise((resolve) => this.dialog.add(ConfirmationDialog, {
            body, confirmLabel: _t("Confirm correction"), confirm: () => resolve(true), cancel: () => resolve(false),
        }, { onClose: () => resolve(false) }));
    }
    async run(task) {
        if (this.state.busy) { return; }
        this.state.busy = true;
        try { await task(); }
        catch (error) {
            this.state.message = error.data?.message || error.message || _t("Connection failed. Retry the pending request.");
            this.state.success = false;
            this.notification.add(this.state.message, { type: "danger" });
        } finally {
            this.focusAfterPatch = true;
            this.state.busy = false;
        }
    }
    async search() {
        if (this.state.pending) { return; }
        await this.run(async () => {
            this.state.results = await this.orm.call("gt.packing.session", "delivery_search",
                [Number(this.state.station), this.state.query]);
        });
    }
    async start(id) {
        if (this.state.pending) { return; }
        await this.run(async () => {
            this.setSession(await this.orm.call("gt.packing.session", "start_packing", [id, Number(this.state.station)]));
            this.state.results = [];
            this.state.message = _t("Packing session ready. Select a parcel and scan.");
            this.state.success = true;
        });
        this.focus();
    }
    focus() { this.input()?.focus(); }
    statusLabel(value) {
        const labels = {draft: _t("Draft"), packing: _t("In Packing"), review: _t("Awaiting Review"),
            verified: _t("Verified"), completed: _t("Completed"), cancelled: _t("Cancelled"),
            superseded: _t("Superseded"), open: _t("Open"), under_review: _t("Under Review"),
            resolved: _t("Resolved"), approved: _t("Exception Approved"), rejected: _t("Rejected")};
        return labels[value] || value;
    }
    exceptionLabel(value) {
        return {unknown_barcode: _t("Unknown barcode"), wrong_product: _t("Wrong product"),
            excess_quantity: _t("Excess quantity"), missing_quantity: _t("Missing quantity"),
            lot_serial_mismatch: _t("Lot or serial mismatch"), missing_product_weight: _t("Missing product weight"),
            weight_mismatch: _t("Weight mismatch"), missing_photo: _t("Missing required photograph"),
            delivery_changed: _t("Delivery changed")}[value] || _t("Packing exception");
    }
    statusClass(value) {
        if (["verified", "completed", "resolved"].includes(value)) { return "text-bg-success"; }
        if (["review", "under_review", "approved"].includes(value)) { return "text-bg-warning"; }
        if (value === "rejected") { return "text-bg-danger"; }
        return "text-bg-secondary";
    }
    pendingKey(id) { return `gt_packing_pending.${user.userId}.${id}`; }
    storePending(pending, id = pending?.session) {
        try {
            if (pending) { window.sessionStorage.setItem(this.pendingKey(id), JSON.stringify(pending)); }
            else { window.sessionStorage.removeItem(this.pendingKey(id)); }
        } catch {
            this.notification.add(_t("Tab storage is unavailable. Keep this page open until any pending scan is acknowledged."), { type: "warning" });
        }
    }
    onScanKeydown(event) {
        if (event.key === "Enter") {
            event.preventDefault();
            if (!event.repeat) { this.scan(); }
        }
    }
    async scan(manual = false) {
        if (this.state.busy || !this.state.parcel || !this.state.session) { return; }
        // Keep the complete original payload after uncertain RPC failure. No new UUID until acknowledged.
        if (!this.state.pending) {
            this.state.pending = { session: this.state.session.id,
                args: [Number(this.state.parcel), this.state.barcode, crypto.randomUUID(),
                    Number(this.state.quantity), this.state.lot, false,
                    Number(this.state.manualProduct) || false, manual ? "manual" : "scan", this.state.reason] };
            this.storePending(this.state.pending);
        }
        await this.run(async () => {
            const pending = this.state.pending;
            let result;
            try {
                result = await this.call("process_barcode", pending.args, pending.session);
            } catch (error) {
                if (["odoo.exceptions.AccessError", "odoo.exceptions.ValidationError"].includes(error.data?.name)) {
                    this.storePending(null, pending.session);
                    this.state.pending = null; // Explicit business error rolls the server transaction back.
                }
                throw error;
            }
            this.state.pending = null;
            this.storePending(null, pending.session);
            if (this.state.session.id !== pending.session) { return; }
            this.state.message = result.message;
            this.state.success = result.accepted;
            if (!["lot_mismatch", "serial_mismatch", "ambiguous_barcode"].includes(result.code)) {
                this.state.barcode = "";
                this.state.lot = "";
                this.state.manualProduct = "";
            }
            this.setSession(await this.call("station_state"));
        });
        this.focus();
    }
    async parcel(action) {
        await this.run(async () => {
            this.setSession(await this.call("parcel_action", [action, Number(this.state.parcel) || false, this.state.parcelName]));
            if (action === "create") { this.state.parcel = String(this.state.session.parcels.at(-1).id); }
            this.state.parcelName = "";
        });
        this.focus();
    }
    async correction(id, move = false) {
        if (this.state.busy || !await this.confirmCorrection(_t("Apply this reasoned scan correction? The original event remains in the audit history."))) { return; }
        await this.run(async () => this.setSession(await this.call("correct_scan",
            [id, this.state.reason, move ? Number(this.state.destination) : false])));
    }
    async workflow(method) {
        await this.run(async () => {
            const result = await this.call(method, ["cancel_session", "supersede_session", "reopen_verification", "refresh_product_weights"].includes(method) ? [this.state.reason] : []);
            if (method === "review_items") {
                this.state.message = result.message;
                this.state.success = result.ok;
                this.setSession(await this.call("station_state"));
            } else {
                this.setSession(result);
                if (result.verification_error) { this.state.message = result.verification_error; this.state.success = false; }
            }
        });
    }
    async recordWeight() {
        await this.run(async () => this.setSession(await this.call("record_weight",
            [Number(this.state.parcel), this.state.weight, this.state.weightUnit, this.state.reason])));
    }
    async recalculate() {
        await this.run(async () => this.setSession(await this.call("recalculate_weight", [Number(this.state.parcel)])));
    }
    async overrideTare() {
        await this.run(async () => this.setSession(await this.call("set_tare",
            [Number(this.state.parcel), this.state.tare, this.state.reason])));
    }
    async choosePhoto(event) {
        const file = event.target.files?.[0];
        if (!file) { return; }
        if (file.size > 10 * 1024 * 1024) {
            this.state.message = _t("Photographs must be at most 10 MiB."); this.state.success = false; return;
        }
        await this.run(async () => {
            const value = await new Promise((resolve, reject) => {
                const reader = new FileReader();
                reader.onload = () => resolve(reader.result);
                reader.onerror = () => reject(new Error(_t("Unable to read photograph. Try file upload again.")));
                reader.readAsDataURL(file);
            });
            this.state.photo = { encoded: value.split(",")[1], filename: file.name, mimetype: file.type };
            this.state.preview = value;
        });
    }
    async uploadPhoto() {
        if (!this.state.photo) { return; }
        await this.run(async () => {
            const file = this.state.photo;
            this.setSession(await this.call("upload_photo", [Number(this.state.parcel), this.state.category,
                file.encoded, file.filename, file.mimetype, this.state.notes, Number(this.state.replaceId) || false, this.state.reason]));
            this.state.photo = null; this.state.preview = ""; this.state.replaceId = "";
        });
    }
    async exceptionAction(exception, action) {
        await this.run(async () => this.setSession(await this.call("exception_action",
            [exception.id, action, this.state.reason, exception.fingerprint])));
    }
    get activeParcel() {
        return this.state.session?.parcels.find((p) => String(p.id) === this.state.parcel);
    }
    get activeContents() {
        return this.state.session?.parcels.find((p) => String(p.id) === this.state.parcel)?.contents || [];
    }
    get locked() {
        return this.state.busy || Boolean(this.state.pending);
    }
}
registry.category("actions").add("gt_packing_station", PackingStation);
