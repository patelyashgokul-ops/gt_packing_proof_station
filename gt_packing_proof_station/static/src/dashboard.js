/** @odoo-module **/
import { Component, onWillStart, proxy } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { _t } from "@web/core/l10n/translation";
import { formatFloat } from "@web/core/utils/numbers";
import { deserializeDateTime, formatDateTime } from "@web/core/l10n/dates";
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
        this.series = [ {key: "shipments", label: _t("Completed shipments")}, {key: "parcels", label: _t("Parcels in completed shipments")},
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
    number(value) { return value === null || value === undefined ? _t("N/A") : formatFloat(value, {digits: [16, 1]}); }
    date(value) { return value ? formatDateTime(deserializeDateTime(value)) : ""; }
    label(value) { return value.replaceAll("_", " "); }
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
