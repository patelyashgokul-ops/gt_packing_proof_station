/** @odoo-module **/
import { Component, onWillStart, proxy } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { _t } from "@web/core/l10n/translation";
import { formatFloat } from "@web/core/utils/numbers";
import { deserializeDate, deserializeDateTime, formatDate, formatDateTime } from "@web/core/l10n/dates";
import { user } from "@web/core/user";

export class PackingDashboard extends Component {
    static template = "gt_packing_proof_station.Dashboard";
    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.sequence = 0;
        this.storageKey = `pps.dashboard.${user.userId}`;
        let filters = { period: "last30" };
        try { filters = JSON.parse(sessionStorage.getItem(this.storageKey)) || filters; } catch { /* Optional tab persistence. */ }
        this.state = proxy({ filters, options: {}, data: null, loading: true, error: "" });
        this.filterFields = [
            { key: "company_id", list: "companies", label: _t("Company") },
            { key: "warehouse_id", list: "warehouses", label: _t("Warehouse") },
            { key: "station_id", list: "stations", label: _t("Packing station") },
            { key: "operation_id", list: "operations", label: _t("Operation type") },
            { key: "operator_id", list: "operators", label: _t("Session owner") },
        ];
        this.periods = [ ["today", _t("Today")], ["yesterday", _t("Yesterday")], ["last7", _t("Last 7 Days")],
            ["last30", _t("Last 30 Days")], ["month", _t("This Month")], ["last_month", _t("Last Month")], ["custom", _t("Custom Range")] ];
        this.series = [ {key: "shipments", label: _t("Completed shipments")}, {key: "parcels", label: _t("Verified nonempty parcels (verification date)")},
            {key: "rejected", label: _t("Rejected scan attempts")}, {key: "approved", label: _t("Exception approvals recorded")} ];
        onWillStart(() => this.load());
    }
    async load() {
        const sequence = ++this.sequence;
        this.state.loading = true;
        this.state.error = "";
        const filters = { ...this.state.filters };
        try {
            const [data, options] = await Promise.all([
                this.orm.call("gt.packing.dashboard", "get_dashboard", [filters]),
                this.orm.call("gt.packing.dashboard", "filter_options", [filters]),
            ]);
            if (sequence !== this.sequence) { return; }
            this.state.data = data;
            this.state.options = options;
            try { sessionStorage.setItem(this.storageKey, JSON.stringify(filters)); } catch { /* Optional. */ }
        } catch (error) {
            if (sequence !== this.sequence) { return; }
            this.state.data = null;
            this.state.error = error.data?.message || error.message || _t("Could not load reporting data. Check your access and retry.");
        } finally {
            if (sequence === this.sequence) { this.state.loading = false; }
        }
    }
    change(key, event) {
        this.state.filters[key] = event.target.value;
        if (["company_id", "warehouse_id"].includes(key)) {
            this.state.filters.station_id = "";
            this.state.filters.operation_id = "";
            this.state.filters.operator_id = "";
        }
        if (key === "company_id") { this.state.filters.warehouse_id = ""; }
        if (this.state.filters.period !== "custom" || (this.state.filters.date_from && this.state.filters.date_to)) { this.load(); }
    }
    reset() { this.state.filters = {period: "last30"}; this.load(); }
    open(action) { return this.action.doAction(action); }
    number(value, digits = 1) { return value === null || value === undefined ? _t("N/A") : formatFloat(value, {digits: [16, digits]}); }
    periodLabel(historical) { return historical ? _t("Selected period") : _t("Live queue"); }
    sampleLabel(insufficient) { return insufficient ? _t("Insufficient activity") : _t("30+ shipments"); }
    reviewLabel(hard) { return hard ? _t("Cannot approve") : _t("Policy controlled"); }
    date(value) { return value ? formatDateTime(deserializeDateTime(value)) : ""; }
    dateOnly(value) { return value ? formatDate(deserializeDate(value)) : ""; }
    label(value, context) {
        if (context === "photo" && value === "missing") { return _t("Missing required photographs"); }
        const labels = { passed: _t("Passed"), pending: _t("Pending"), mismatch: _t("Mismatch"),
            exception: _t("Exception Approved"), missing: _t("Missing Weight"), not_required: _t("Not Required"),
            invalidated: _t("Invalidated"), measured: _t("Measured"), required: _t("Required"), unmeasured: _t("Unmeasured"),
            complete: _t("Complete"), approved: _t("Exception Approved"), open_box: _t("Open Box"),
            sealed_parcel: _t("Sealed Parcel"), shipping_label: _t("Shipping Label"), damage: _t("Damage (optional)"), other: _t("Other (optional)"),
            unknown_barcode: _t("Unknown barcode"), wrong_product: _t("Wrong product"), excess_quantity: _t("Excess quantity"),
            missing_quantity: _t("Missing quantity"), lot_mismatch: _t("Lot mismatch"), serial_mismatch: _t("Serial mismatch"),
            lot_serial_mismatch: _t("Lot / serial mismatch"), missing_product_weight: _t("Missing product weight"), weight_mismatch: _t("Weight mismatch"),
            missing_photo: _t("Missing required photograph"), delivery_changed: _t("Delivery changed"),
            open: _t("Open"), under_review: _t("Under review"), resolved: _t("Resolved"), rejected: _t("Rejected"),
            superseded: _t("Superseded"), draft: _t("Draft"), packing: _t("In packing"), review: _t("Awaiting review"), verified: _t("Verified"),
            assigned: _t("Ready"), confirmed: _t("Waiting"), waiting: _t("Waiting for another operation") };
        return labels[value] || value.replaceAll("_", " ");
    }
    bar(value, key) {
        const maximum = Math.max(1, ...this.state.data.trend.rows.map((r) => r[key]));
        return `height:${100*value/maximum}%`;
    }
    record(model, id) { return this.open({type: "ir.actions.act_window", res_model: model, res_id: id, views: [[false, "form"]]}); }
    async print(row) {
        const action = await this.orm.call("gt.packing.shipment.snapshot", "action_final_report", [[row.id]]);
        return this.open(action);
    }
}
registry.category("actions").add("gt_packing_dashboard", PackingDashboard);
registry.category("actions").add("gt_packing_drilldown", async (env, action) => {
    const result = await env.services.orm.call("gt.packing.dashboard", "get_drilldown", [action.params.filters, action.params.path, action.params.identity]);
    return env.services.action.doAction(result);
});
