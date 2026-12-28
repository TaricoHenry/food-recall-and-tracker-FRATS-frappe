frappe.pages["recall-dashboard"].on_page_load = (wrapper) => {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Dashboard"), single_column: true });
	wrapper.$dash = $('<div class="p-4"></div>').appendTo(page.main);
	page.set_primary_action(__("Trace a batch"), () => frappe.set_route("batch-trace"));
	if (fdirt.can_flag()) page.add_inner_button(__("Flag an issue"), () => frappe.new_doc("Recall Case"));
	if (fdirt.can_stock()) page.add_inner_button(__("Receive a batch"), () => frappe.new_doc("Batch Receipt"));
	if (fdirt.can_order()) page.add_inner_button(__("New order"), () => frappe.new_doc("Customer Order"));
	if (fdirt.can_report()) page.add_inner_button(__("New recall report"), () => frappe.new_doc("Recall Report"));
	frappe.dom.set_style(`
		.fdirt-tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin-bottom:32px}
		.fdirt-tile{display:block;text-align:left;background:var(--card-bg);border:1px solid var(--border-color);border-radius:10px;padding:14px 16px;color:var(--text-color)}
		button.fdirt-tile:hover{border-color:var(--gray-500)}
		.fdirt-tile b{display:block;font-size:26px;line-height:1.2;font-weight:600;font-variant-numeric:tabular-nums}
		.fdirt-tile.red b{color:var(--red-600)}.fdirt-tile.amber b{color:var(--orange-600,#b45309)}`);
	wrapper.$dash.on("click", "[data-tile]", (e) => {
		const t = wrapper.tiles[$(e.currentTarget).data("tile")];
		frappe.route_options = { ...t.filters };
		frappe.set_route("List", t.doctype, "List");
	});
};

frappe.pages["recall-dashboard"].on_page_show = async (wrapper) => {
	const { message: d } = await frappe.call({ method: "fdirt.trace.dashboard", type: "GET" });
	wrapper.tiles = d.tiles;
	const tile = (t, i) => {
		const inner = `<b>${fdirt.num(t.value)}</b>${fdirt.esc(t.label)}`;
		const tone = t.value ? t.tone : "";
		return t.doctype && frappe.model.can_read(t.doctype) ? `<button class="fdirt-tile ${tone}" data-tile="${i}">${inner}</button>` : `<div class="fdirt-tile ${tone}">${inner}</div>`;
	};
	const section = (title, html) => `<div class="fdirt-section"><h4>${title}</h4>${html}</div>`;
	wrapper.$dash.html(`
		<div class="fdirt-tiles">${d.tiles.map(tile).join("")}</div>
		${section(__("Open recall cases"), fdirt.table(
			[
				{ label: __("Case"), get: (r) => fdirt.link("Recall Case", r.name) },
				{ label: __("Status"), get: (r) => fdirt.pill(r.status) },
				{ label: __("Product"), get: (r) => fdirt.esc(r.product_name) },
				{ label: __("Batch code"), get: (r) => fdirt.link("Supplier Batch", r.batch, r.batch_code) },
				{ label: __("Supplier"), get: (r) => fdirt.esc(r.supplier_name) },
				{ label: __("Reason"), get: (r) => fdirt.esc(r.reason) },
			],
			d.cases,
			__("No open recall cases.")
		))}
		${section(__("Orders needing reallocation"), fdirt.table(
			[
				{ label: __("Order"), get: (r) => (frappe.model.can_read("Customer Order") ? fdirt.link("Customer Order", r.name) : fdirt.esc(r.name)) },
				{ label: __("Customer"), get: (r) => fdirt.esc(r.customer_name) },
				{ label: __("Delivery date"), get: (r) => fdirt.date(r.delivery_date) },
				{ label: __("Why"), get: (r) => fdirt.esc(r.reallocation_reason) },
			],
			d.orders,
			__("No orders need reallocation.")
		))}
		${section(__("Stock by warehouse"), fdirt.table(
			[
				{ label: __("Warehouse"), get: (r) => fdirt.esc(r.location_name) },
				{ label: __("On hand"), num: 1, get: (r) => fdirt.num(r.on_hand) },
				{ label: __("Available"), num: 1, get: (r) => fdirt.num(r.available) },
				{ label: __("On hold or recalled"), num: 1, get: (r) => fdirt.num(r.held) },
				{ label: __("Quarantined or damaged"), num: 1, get: (r) => fdirt.num(r.unusable) },
				{ label: __("In transit to here"), num: 1, get: (r) => fdirt.num(r.in_transit) },
			],
			d.stock,
			__("No warehouses yet.")
		))}
		${section(__("Expired or expiring within 30 days"), fdirt.table(
			[
				{ label: __("Batch"), get: (r) => fdirt.link("Supplier Batch", r.name) },
				{ label: __("Batch code"), get: (r) => fdirt.esc(r.batch_code) },
				{ label: __("Product"), get: (r) => fdirt.esc(r.product_name) },
				{ label: __("Expiry date"), get: (r) => fdirt.date(r.expiry_date) },
				{ label: __("Quantity"), num: 1, get: (r) => `${fdirt.num(r.quantity)} ${fdirt.esc(r.uom)}` },
			],
			d.expiring,
			__("Nothing expires in the next 30 days.")
		))}
		${d.recall_reports ? section(__("Recall reports"), fdirt.table(
			[
				{ label: __("Report"), get: (r) => fdirt.link("Recall Report", r.name) },
				{ label: __("Batch"), get: (r) => fdirt.link("Supplier Batch", r.batch) },
				{ label: __("Status"), get: (r) => fdirt.pill(r.status, r.status === "Confirmed" ? "green" : "gray") + (r.incomplete ? " " + fdirt.pill(__("Incomplete"), "red") : "") },
				{ label: __("Generated"), get: (r) => fdirt.time(r.generated_at) },
				{ label: __("By"), get: (r) => fdirt.esc(r.generated_by) },
			],
			d.recall_reports,
			__("No recall reports yet.")
		)) : ""}
		${d.reports.length ? section(__("Other reports"), `<div style="display:flex;flex-wrap:wrap;gap:4px 24px;padding-top:4px">${d.reports
			.map((r) => `<a href="/desk/query-report/${encodeURIComponent(r)}">${fdirt.esc(__(r))}</a>`)
			.join("")}</div>`) : ""}`);
};
