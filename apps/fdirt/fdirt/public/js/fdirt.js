// Shared helpers for the Food Recall screens.
frappe.provide("fdirt");

const CORE = "fdirt.food_recall.doctype.";
fdirt.method = (doctype, fn) => `${CORE}${frappe.scrub(doctype)}.${frappe.scrub(doctype)}.${fn}`;
fdirt.has = (...roles) =>
	frappe.session.user === "Administrator" || roles.some((r) => frappe.user_roles.includes(r));
fdirt.is_manager = () => fdirt.has("Operations Manager", "FDIRT Administrator");
fdirt.can_stock = () => fdirt.is_manager() || fdirt.has("Warehouse Staff");
fdirt.can_order = () => fdirt.is_manager() || fdirt.has("Dispatch Staff");
fdirt.can_report = () => fdirt.is_manager() || fdirt.has("Recall Reviewer");
fdirt.can_flag = () => fdirt.can_stock() || fdirt.can_order() || fdirt.can_report() || fdirt.has("Executive", "Records Editor");

fdirt.esc = (v) => frappe.utils.escape_html(v === null || v === undefined ? "" : String(v));
fdirt.num = (v) => fdirt.esc(parseFloat(flt(v, 3)));
fdirt.date = (v) => (v ? `<span class="text-nowrap">${frappe.datetime.str_to_user(v)}</span>` : "–");
fdirt.time = (v) => (v ? `<span class="text-nowrap">${frappe.datetime.str_to_user(v.split(".")[0])}</span>` : "–");
fdirt.link = (doctype, name, label) =>
	name ? `<a href="/desk/${frappe.router.slug(doctype)}/${encodeURIComponent(name)}">${fdirt.esc(label || name)}</a>` : "–";

// Posted records can be created but never edited, so roles get "create" without "write".
// Frappe's form would lock the fields of a new one too. Unlock those; the server still decides.
const saved_perm = frappe.perm.get_perm;
frappe.perm.get_perm = (doctype, doc) => {
	const perm = saved_perm(doctype, doc);
	const fresh = doc && doc.__islocal && perm[0] && perm[0].create && !perm[0].write;
	return fresh ? [{ ...perm[0], write: 1 }, ...perm.slice(1)] : perm;
};

fdirt.TONES = {
	Available: "green", "On Hold": "orange", Recalled: "red", Expired: "red", "Past best before": "red",
	Draft: "gray", Pending: "blue", "Partially Dispatched": "orange", "Fully Dispatched": "green", Cancelled: "gray",
	"In Transit": "blue", Discrepancy: "red", Completed: "green",
	"Pending Approval": "orange", Approved: "green", Rejected: "gray",
	"In Quarantine": "orange", Closed: "green",
	"Under Investigation": "orange", "Pending Attention": "red", Confirmed: "red", Released: "green", Reversed: "gray",
};
fdirt.pill = (s, tone) => `<span class="indicator-pill ${tone || fdirt.TONES[s] || "gray"} no-indicator-dot">${fdirt.esc(__(s))}</span>`;

fdirt.table = (cols, rows, empty) => `
	<div class="fdirt-scroll"><table class="fdirt-table"><thead><tr>${cols
		.map((c) => `<th class="${c.num ? "num" : ""}">${fdirt.esc(c.label)}</th>`)
		.join("")}</tr></thead><tbody>${
	rows.length
		? rows.map((r) => `<tr>${cols.map((c) => `<td class="${c.num ? "num" : ""}">${c.get(r)}</td>`).join("")}</tr>`).join("")
		: `<tr><td colspan="${cols.length}" class="text-muted">${fdirt.esc(empty)}</td></tr>`
}</tbody></table></div>`;

// One id per opened form: a double click or a resent request can't be recorded twice.
fdirt.stamp = (frm) => {
	if (frm.is_new() && !frm.doc.request_id) frm.doc.request_id = frappe.utils.get_random(24);
};

// Ask for a few details, call the server, reload. Errors keep the dialog open with what was typed.
fdirt.ask = (frm, { title, fields, label, method, args, danger, note }) => {
	const d = new frappe.ui.Dialog({
		title,
		fields: [...(note ? [{ fieldtype: "HTML", options: `<p class="text-muted">${fdirt.esc(note)}</p>` }] : []), ...fields],
		primary_action_label: label,
		primary_action(values) {
			d.disable_primary_action();
			frappe
				.call({ method, args: { ...args, ...values }, freeze: true })
				.then(() => {
					d.hide();
					frm.reload_doc();
				})
				.always(() => d.enable_primary_action());
		},
	});
	if (danger) d.get_primary_btn().removeClass("btn-primary").addClass("btn-danger");
	d.show();
	return d;
};
fdirt.reason = (label) => ({ fieldname: "reason", fieldtype: "Small Text", label: label || __("Reason"), reqd: 1 });
fdirt.evidence = () => ({ fieldname: "evidence", fieldtype: "Small Text", label: __("Evidence that the stock is safe"), reqd: 1 });

fdirt.active = (frm, ...fields) => fields.forEach((f) => frm.set_query(f, () => ({ filters: { disabled: 0 } })));

fdirt.lock = (frm) => {
	if (!frm.is_new()) {
		frm.disable_save();
		frm.fields.forEach((f) => f.df.fieldname && frm.set_df_property(f.df.fieldname, "read_only", 1));
	}
};

fdirt.stock_table = (d) =>
	fdirt.table(
		[
			{ label: __("Location"), get: (r) => fdirt.esc(r.location_name) },
			{ label: __("Status"), get: (r) => fdirt.pill(r.status) + (r.hold_reason ? ` <span class="text-muted">${fdirt.esc(r.hold_reason)}</span>` : "") },
			{ label: __("On hand"), num: 1, get: (r) => fdirt.num(r.on_hand) },
			{ label: __("Available"), num: 1, get: (r) => fdirt.num(r.available) },
			{ label: __("Withheld"), num: 1, get: (r) => fdirt.num(r.withheld) },
			{ label: __("Reserved"), num: 1, get: (r) => fdirt.num(r.reserved) },
			{ label: __("Quarantined"), num: 1, get: (r) => fdirt.num(r.quarantined) },
			{ label: __("Damaged"), num: 1, get: (r) => fdirt.num(r.damaged) },
			{ label: __("In transit"), num: 1, get: (r) => fdirt.num(r.in_transit) },
		],
		d.locations,
		__("No stock is recorded for this batch.")
	);

fdirt.movement_table = (d) => {
	const end = (place, state) => (place ? `${fdirt.esc(place)}<span class="text-muted">, ${fdirt.esc(__(state)).toLowerCase()}</span>` : `<span class="text-muted">${__("Outside")}</span>`);
	return fdirt.table(
		[
			{ label: __("When"), get: (r) => fdirt.time(r.posted_at) },
			{ label: __("Type"), get: (r) => fdirt.esc(__(r.movement_type)) },
			{ label: __("Quantity"), num: 1, get: (r) => fdirt.num(r.quantity) },
			{ label: __("From"), get: (r) => end(r.from_location_name, r.from_state) },
			{ label: __("To"), get: (r) => end(r.to_location_name, r.to_state) },
			{ label: __("Record"), get: (r) => fdirt.link(r.reference_doctype, r.reference_name) },
			{ label: __("User"), get: (r) => fdirt.esc(r.user) },
		],
		d.movements,
		__("No movements are recorded for this batch.")
	);
};

fdirt.trace = (batch) => frappe.call({ method: "fdirt.trace.trace", args: { batch }, type: "GET" }).then((r) => r.message);

// The server ends idle sessions too. This signs out an untouched screen, which Frappe's own
// background requests would otherwise keep alive (NFR-SEC2).
(() => {
	const LIMIT = 20 * 60 * 1000;
	const KEY = "fdirt_last_activity";
	const touch = frappe.utils.throttle(() => localStorage.setItem(KEY, Date.now()), 5000);
	localStorage.setItem(KEY, Date.now());
	["mousedown", "keydown", "touchstart", "wheel"].forEach((e) => document.addEventListener(e, touch, { passive: true }));
	const timer = setInterval(() => {
		if (Date.now() - Number(localStorage.getItem(KEY)) < LIMIT) return;
		clearInterval(timer);
		frappe.call({ method: "logout" }).always(() => (window.location.href = "/login"));
	}, 15000);
})();

frappe.dom.set_style(`
.fdirt-scroll{overflow-x:auto}
.fdirt-table{width:100%;border-collapse:collapse;font-size:var(--text-base);font-variant-numeric:tabular-nums}
.fdirt-table th{font-weight:500;color:var(--text-muted);text-align:left;padding:8px 16px 8px 0;border-bottom:1px solid var(--border-color);white-space:nowrap}
.fdirt-table td{padding:9px 16px 9px 0;border-bottom:1px solid var(--border-color);vertical-align:top}
.fdirt-table .num{text-align:right}
.fdirt-table .num,.fdirt-table a,.fdirt-table .indicator-pill{white-space:nowrap}
.fdirt-section{margin:0 0 28px}.fdirt-section>h4{font-size:var(--text-lg);font-weight:600;margin:0 0 6px}
.fdirt-gap{border:1px solid var(--red-300);background:var(--red-50);color:var(--red-800);border-radius:8px;padding:12px 16px;margin-bottom:24px}
.fdirt-gap ul{margin:6px 0 0;padding-left:20px}
`);
