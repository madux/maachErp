/** @odoo-module **/

import { Component, markup, onWillStart, onWillUnmount, useEffect, useRef, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { loadJS } from "@web/core/assets";

const PALETTE = [
    "#4f46e5", "#16a34a", "#f59e0b", "#ef4444", "#0891b2", "#8b5cf6",
    "#db2777", "#ea580c", "#0f766e", "#64748b", "#84cc16", "#2563eb",
];

const PERIODS = [
    ["today", "Today"],
    ["this_week", "This Week"],
    ["this_month", "This Month"],
    ["last_30", "Last 30 Days"],
    ["this_quarter", "This Quarter"],
    ["last_month", "Last Month"],
    ["this_year", "This Year"],
    ["last_year", "Last Year"],
    ["all", "All Time"],
    ["custom", "Custom Range"],
];

function iso(d) {
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function periodRange(period) {
    const now = new Date();
    const y = now.getFullYear();
    const m = now.getMonth();
    switch (period) {
        case "today":
            return [iso(now), iso(now)];
        case "this_week": {
            const start = new Date(now);
            start.setDate(now.getDate() - ((now.getDay() + 6) % 7));
            return [iso(start), iso(now)];
        }
        case "this_month":
            return [iso(new Date(y, m, 1)), iso(new Date(y, m + 1, 0))];
        case "last_month":
            return [iso(new Date(y, m - 1, 1)), iso(new Date(y, m, 0))];
        case "last_30": {
            const start = new Date(now);
            start.setDate(now.getDate() - 29);
            return [iso(start), iso(now)];
        }
        case "this_quarter": {
            const q = Math.floor(m / 3) * 3;
            return [iso(new Date(y, q, 1)), iso(new Date(y, q + 3, 0))];
        }
        case "this_year":
            return [iso(new Date(y, 0, 1)), iso(new Date(y, 11, 31))];
        case "last_year":
            return [iso(new Date(y - 1, 0, 1)), iso(new Date(y - 1, 11, 31))];
        default:
            return ["", ""];
    }
}

export class DynamicReportDashboard extends Component {
    setup() {
        this.orm = useService("orm");
        this.actionService = useService("action");
        this.notification = useService("notification");
        this.root = useRef("root");
        this.charts = [];
        this.periods = PERIODS;
        const [dateFrom, dateTo] = periodRange("this_year");
        this.state = useState({
            menu: [],
            currency: { symbol: "", position: "before", decimals: 2 },
            company: "",
            isManager: false,
            configId: null,
            sectionId: null,
            expanded: {},
            collapsed: false,
            period: "this_year",
            dateFrom,
            dateTo,
            departmentId: "",
            branchId: "",
            data: null,
            loading: true,
            error: null,
        });

        onWillStart(async () => {
            await loadJS("/web/static/lib/Chart/Chart.js");
            const res = await this.orm.call("dynamic.dashboard.engine", "get_menu", []);
            this.state.menu = res.configs;
            this.state.currency = res.currency;
            this.state.company = res.company;
            this.state.isManager = res.is_manager;
            const params = (this.props.action && this.props.action.params) || {};
            const wanted = res.configs.find((c) => c.id === params.config_id) || res.configs[0];
            if (wanted) {
                this.state.configId = wanted.id;
                this.state.expanded[wanted.id] = true;
                await this.load();
            } else {
                this.state.loading = false;
            }
        });

        useEffect(
            () => {
                this.renderCharts();
            },
            () => [this.state.data]
        );
        onWillUnmount(() => this.destroyCharts());
    }

    // ------------------------------------------------------------------ data
    get activeConfig() {
        return this.state.menu.find((c) => c.id === this.state.configId);
    }

    async load() {
        if (!this.state.configId) {
            return;
        }
        this.state.loading = true;
        this.state.error = null;
        try {
            const filters = {
                date_from: this.state.period === "all" ? false : this.state.dateFrom || false,
                date_to: this.state.period === "all" ? false : this.state.dateTo || false,
                department_id: this.state.departmentId ? parseInt(this.state.departmentId) : false,
                branch_id: this.state.branchId ? parseInt(this.state.branchId) : false,
            };
            const data = await this.orm.call("dynamic.dashboard.engine", "get_dashboard_data", [
                this.state.configId,
                filters,
                this.state.sectionId || false,
            ]);
            this.destroyCharts();
            this.state.data = data;
        } catch (e) {
            this.state.error = (e && e.data && e.data.message) || (e && e.message) || String(e);
            this.state.data = null;
        } finally {
            this.state.loading = false;
        }
    }

    // ------------------------------------------------------------ navigation
    async selectConfig(config) {
        const sameConfig = this.state.configId === config.id && !this.state.sectionId;
        this.state.expanded[config.id] = sameConfig ? !this.state.expanded[config.id] : true;
        if (sameConfig) {
            return;
        }
        if (this.state.configId !== config.id) {
            this.state.departmentId = "";
            this.state.branchId = "";
        }
        this.state.configId = config.id;
        this.state.sectionId = null;
        await this.load();
    }

    async selectSection(config, section) {
        if (this.state.configId !== config.id) {
            this.state.departmentId = "";
            this.state.branchId = "";
        }
        this.state.configId = config.id;
        this.state.sectionId = section.id;
        await this.load();
    }

    toggleSidebar() {
        this.state.collapsed = !this.state.collapsed;
        setTimeout(() => this.charts.forEach((c) => c.resize && c.resize()), 260);
    }

    async onPeriodChange(ev) {
        this.state.period = ev.target.value;
        if (this.state.period !== "custom") {
            const [f, t] = periodRange(this.state.period);
            this.state.dateFrom = f;
            this.state.dateTo = t;
            await this.load();
        }
    }

    async onDateChange(which, ev) {
        this.state[which] = ev.target.value;
        if (this.state.dateFrom && this.state.dateTo) {
            await this.load();
        }
    }

    async onFilterChange(which, ev) {
        this.state[which] = ev.target.value;
        await this.load();
    }

    openConfiguration() {
        this.actionService.doAction("dynamic_report_dashboard.action_dynamic_dashboard_config");
    }

    openRecords(domain, title) {
        if (!domain || !this.state.data) {
            return;
        }
        this.actionService.doAction({
            type: "ir.actions.act_window",
            name: title || this.state.data.title,
            res_model: this.state.data.model,
            views: [
                [false, "list"],
                [false, "form"],
            ],
            domain,
            target: "current",
        });
    }

    openRecord(resId) {
        this.actionService.doAction({
            type: "ir.actions.act_window",
            res_model: this.state.data.model,
            res_id: resId,
            views: [[false, "form"]],
            target: "current",
        });
    }

    printDashboard() {
        window.print();
    }

    exportTable(table) {
        const esc = (v) => `"${String(v === null || v === undefined ? "" : v).replace(/"/g, '""')}"`;
        const lines = [table.columns.map((c) => esc(c.label)).join(",")];
        for (const row of table.rows) {
            lines.push(table.columns.map((c) => esc(row[c.key])).join(","));
        }
        const blob = new Blob(["﻿" + lines.join("\n")], { type: "text/csv;charset=utf-8" });
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = `${(table.title || "report").replace(/[^a-z0-9]+/gi, "_")}.csv`;
        document.body.appendChild(a);
        a.click();
        setTimeout(() => {
            URL.revokeObjectURL(a.href);
            a.remove();
        }, 0);
    }

    // ------------------------------------------------------------ formatting
    num(value, decimals = 0) {
        const v = Number(value || 0);
        return v.toLocaleString(undefined, { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
    }

    compact(value) {
        const v = Number(value || 0);
        const abs = Math.abs(v);
        if (abs >= 1e9) return (v / 1e9).toFixed(1).replace(/\.0$/, "") + "B";
        if (abs >= 1e6) return (v / 1e6).toFixed(1).replace(/\.0$/, "") + "M";
        if (abs >= 1e3) return (v / 1e3).toFixed(1).replace(/\.0$/, "") + "K";
        return this.num(v, abs % 1 ? 1 : 0);
    }

    money(value, compact = false) {
        const cur = this.state.currency;
        const body = compact ? this.compact(value) : this.num(value, cur.decimals);
        return cur.position === "after" ? `${body} ${cur.symbol}` : `${cur.symbol} ${body}`;
    }

    hours(value) {
        const h = Number(value || 0);
        if (h < 1) return `${Math.round(h * 60)} min`;
        if (h < 48) return `${h.toFixed(1)} h`;
        return `${(h / 24).toFixed(1)} days`;
    }

    fmt(value, fmt, compact = false) {
        if (value === null || value === undefined || value === false) {
            return fmt === "text" ? "" : "–";
        }
        switch (fmt) {
            case "money":
                return this.money(value, compact);
            case "percent":
            case "percent_bar":
                return `${this.num(value, 1)}%`;
            case "hours":
                return this.hours(value);
            case "delta":
                return `${value > 0 ? "▲" : value < 0 ? "▼" : ""} ${this.num(Math.abs(value), 1)}%`;
            case "number":
                return compact ? this.compact(value) : this.num(value, Number(value) % 1 ? 1 : 0);
            default:
                return String(value);
        }
    }

    tokens(text) {
        return String(text || "")
            .replace(/\{money:(-?[\d.eE+-]+)\}/g, (m, v) => this.money(parseFloat(v)))
            .replace(/\{hours:(-?[\d.eE+-]+)\}/g, (m, v) => this.hours(parseFloat(v)));
    }

    rich(text) {
        // server escapes record names before adding <b> tags
        return markup(this.tokens(text));
    }

    cap(value) {
        return Math.max(0, Math.min(Number(value || 0), 100));
    }

    same(a, b) {
        return String(a) === String(b);
    }

    cardValue(card) {
        return this.fmt(card.value, card.fmt, card.fmt === "money" && Math.abs(card.value) >= 1e6);
    }

    deltaClass(delta) {
        if (delta === null || delta === undefined) return "";
        return delta > 0 ? "o_drd_up" : delta < 0 ? "o_drd_down" : "o_drd_flat";
    }

    chartCol(size) {
        return { full: "o_drd_col_12", half: "o_drd_col_6", third: "o_drd_col_4", twothird: "o_drd_col_8" }[size] || "o_drd_col_6";
    }

    // ---------------------------------------------------------------- charts
    destroyCharts() {
        for (const chart of this.charts) {
            try {
                chart.destroy();
            } catch {
                // ignore
            }
        }
        this.charts = [];
    }

    renderCharts() {
        const data = this.state.data;
        if (!data || !this.root.el || !window.Chart) {
            return;
        }
        this.destroyCharts();
        for (const spec of data.charts || []) {
            const canvas = this.root.el.querySelector(`canvas[data-chart="${spec.key}"]`);
            if (canvas) {
                try {
                    this.charts.push(new window.Chart(canvas.getContext("2d"), this.chartConfig(spec)));
                } catch (e) {
                    console.error("Dynamic dashboard chart error", spec.key, e);
                }
            }
        }
    }

    chartConfig(spec) {
        const Chart = window.Chart;
        const legacy = !!(Chart.defaults && Chart.defaults.global); // Chart.js 2.x (Odoo 16) vs 3+/4 (Odoo 17)
        const circle = ["doughnut", "pie"].includes(spec.type);
        const horizontal = spec.type === "hbar";
        let type = spec.type;
        if (horizontal) type = legacy ? "horizontalBar" : "bar";
        const hasRight = !circle && !horizontal && spec.datasets.some((d) => d.axis === "right");
        const self = this;
        const tick = (fmt) => (value) => (fmt === "money" ? self.money(value, true) : self.compact(value));

        const datasets = spec.datasets.map((ds, i) => {
            const color = PALETTE[i % PALETTE.length];
            const out = { label: ds.label, data: ds.data };
            if (circle) {
                out.backgroundColor = ds.data.map((_, j) => PALETTE[j % PALETTE.length]);
                out.borderColor = "#ffffff";
                out.borderWidth = 2;
                return out;
            }
            const kind = ds.kind || (type === "line" ? "line" : "bar");
            if (kind !== type && !horizontal) out.type = kind;
            if (kind === "line") {
                out.borderColor = ds.dashed ? "#ea580c" : color;
                out.backgroundColor = ds.fill ? color + "22" : color;
                out.fill = !!ds.fill;
                out.borderWidth = 2;
                out.pointRadius = spec.labels.length > 40 ? 0 : 3;
                out.spanGaps = true;
                if (legacy) out.lineTension = 0.3;
                else out.tension = 0.3;
                if (ds.dashed) out.borderDash = [6, 4];
            } else {
                out.backgroundColor = color + (spec.datasets.length > 1 ? "cc" : "dd");
                out.borderColor = color;
                out.borderWidth = 0;
                if (legacy) out.maxBarThickness = 38;
                else {
                    out.maxBarThickness = 38;
                    out.borderRadius = 4;
                }
            }
            if (hasRight) out.yAxisID = ds.axis === "right" ? "y1" : "y";
            out.order = kind === "line" ? 0 : 1;
            return out;
        });

        const valueFmt = spec.fmt || (spec.datasets[0] && spec.datasets[0].fmt) || "number";
        const rightFmt = (spec.datasets.find((d) => d.axis === "right") || {}).fmt || "number";
        const leftFmt = (spec.datasets.find((d) => d.axis !== "right") || {}).fmt || valueFmt;
        const showLegend = circle || spec.datasets.length > 1;
        const onClick = (evt, elements) => {
            const els = elements || [];
            if (!els.length || !spec.domains) return;
            const idx = els[0].index !== undefined ? els[0].index : els[0]._index;
            const dom = spec.domains[idx];
            if (dom) this.openRecords(dom, `${spec.title}: ${spec.labels[idx]}`);
        };
        const tooltipLabel = (label, value, dsIndex) => {
            const ds = spec.datasets[dsIndex] || {};
            const f = ds.fmt || valueFmt;
            return ` ${label}: ${this.fmt(value, f)}`;
        };

        const options = { responsive: true, maintainAspectRatio: false, onClick };
        if (legacy) {
            options.legend = { display: showLegend, position: "bottom", labels: { boxWidth: 12, fontSize: 11 } };
            options.tooltips = {
                mode: circle ? "nearest" : "index",
                intersect: circle,
                callbacks: {
                    label: (item, d) => {
                        const ds = d.datasets[item.datasetIndex];
                        const val = circle ? ds.data[item.index] : horizontal ? item.xLabel : item.yLabel;
                        const lbl = circle ? d.labels[item.index] : ds.label;
                        return tooltipLabel(lbl, val, item.datasetIndex);
                    },
                },
            };
            if (circle) {
                options.cutoutPercentage = spec.type === "doughnut" ? 62 : 0;
            } else {
                const valueAxis = (id, fmt, position, grid = true) => ({
                    id,
                    position,
                    gridLines: { drawOnChartArea: grid, color: "#eef0f4", zeroLineColor: "#e2e8f0" },
                    ticks: { beginAtZero: true, callback: tick(fmt), fontSize: 11 },
                });
                const catAxis = { gridLines: { display: false }, ticks: { fontSize: 11, autoSkip: true, maxRotation: 0 } };
                if (horizontal) {
                    options.scales = { xAxes: [valueAxis("x", valueFmt, "bottom")], yAxes: [catAxis] };
                } else {
                    const yAxes = [valueAxis("y", leftFmt, "left")];
                    if (hasRight) yAxes.push(valueAxis("y1", rightFmt, "right", false));
                    options.scales = { xAxes: [catAxis], yAxes };
                }
            }
        } else {
            options.interaction = { mode: circle ? "nearest" : "index", intersect: circle };
            options.plugins = {
                legend: { display: showLegend, position: "bottom", labels: { boxWidth: 12, font: { size: 11 } } },
                tooltip: {
                    callbacks: {
                        label: (ctx) => {
                            const val = circle ? ctx.raw : horizontal ? ctx.parsed.x : ctx.parsed.y;
                            const lbl = circle ? ctx.label : ctx.dataset.label;
                            return tooltipLabel(lbl, val, ctx.datasetIndex);
                        },
                    },
                },
            };
            if (circle) {
                options.cutout = spec.type === "doughnut" ? "62%" : 0;
            } else {
                const valueAxis = (fmt, position, grid = true) => ({
                    position,
                    beginAtZero: true,
                    grid: { drawOnChartArea: grid, color: "#eef0f4" },
                    ticks: { callback: tick(fmt), font: { size: 11 } },
                });
                const catAxis = { grid: { display: false }, ticks: { font: { size: 11 }, autoSkip: true, maxRotation: 0 } };
                if (horizontal) {
                    options.indexAxis = "y";
                    options.scales = { x: valueAxis(valueFmt, "bottom"), y: catAxis };
                } else {
                    options.scales = { x: catAxis, y: valueAxis(leftFmt, "left") };
                    if (hasRight) options.scales.y1 = valueAxis(rightFmt, "right", false);
                }
            }
        }
        return { type, data: { labels: spec.labels, datasets }, options };
    }
}

DynamicReportDashboard.template = "dynamic_report_dashboard.Dashboard";

registry.category("actions").add("dynamic_report_dashboard", DynamicReportDashboard);
