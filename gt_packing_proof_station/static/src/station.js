/** @odoo-module **/
import { Component, computed, onMounted, onPatched, onWillStart, proxy, signal, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { router } from "@web/core/browser/router";
import { _t } from "@web/core/l10n/translation";
import { user } from "@web/core/user";

export class PackingStation extends Component {
    static template = "gt_packing_proof_station.Station";
    props = useProps();
    input = signal.ref();
    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.state = proxy({ stations: [], station: "", query: "", results: [], session: null,
            parcel: "", barcode: "", lot: "", quantity: 1, busy: false, message: "", success: false,
            pending: null, parcelName: "", reason: "", destination: "", manualProduct: "" });
        // OWL 3 t-model binds writable signals, while the ledger view uses a reactive proxy.
        this.formModels = Object.fromEntries([
            "station", "query", "parcel", "barcode", "lot", "quantity", "parcelName", "reason",
            "destination", "manualProduct",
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
        this.state.session = value;
        this.state.station = String(value.station_id);
        if (!value.parcels.some((p) => String(p.id) === this.state.parcel)) {
            this.state.parcel = String(value.parcels[0]?.id || "");
        }
        router.pushState({ packing_session_id: value.id });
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
        await this.run(async () => this.setSession(await this.call("correct_scan",
            [id, this.state.reason, move ? Number(this.state.destination) : false])));
    }
    async workflow(method) {
        await this.run(async () => {
            const result = await this.call(method, ["cancel_session", "supersede_session"].includes(method) ? [this.state.reason] : []);
            if (method === "review_items") {
                this.state.message = result.message;
                this.state.success = result.ok;
                this.setSession(await this.call("station_state"));
            } else { this.setSession(result); }
        });
    }
    get activeContents() {
        return this.state.session?.parcels.find((p) => String(p.id) === this.state.parcel)?.contents || [];
    }
    get locked() {
        return this.state.busy || Boolean(this.state.pending);
    }
}
registry.category("actions").add("gt_packing_station", PackingStation);
