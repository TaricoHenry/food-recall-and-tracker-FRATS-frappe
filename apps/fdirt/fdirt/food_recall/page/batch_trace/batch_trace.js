frappe.pages["batch-trace"].on_page_load = (wrapper) => {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Batch Trace"), single_column: true });
	const $body = $(`<div class="p-4">
		<form class="fdirt-search" style="display:flex;gap:8px;max-width:640px;margin-bottom:24px">
			<input type="search" class="form-control" aria-label="${__("Search batches")}" placeholder="${__("Supplier, product, batch code or order number")}">
			<button class="btn btn-primary" type="submit">${__("Search")}</button>
		</form><div class="fdirt-results"></div></div>`).appendTo(page.main);
	const $results = $body.find(".fdirt-results");
	const $input = $body.find("input");
	wrapper.trace_page = { page, $results, $input };
	$body.find("form").on("submit", (e) => {
		e.preventDefault();
		if (frappe.get_route()[1]) frappe.set_route("batch-trace");
		search(wrapper);
	});
	$results.on("click", "[data-batch]", (e) => {
		e.preventDefault();
		frappe.set_route("batch-trace", $(e.currentTarget).data("batch"));
	});
};

frappe.pages["batch-trace"].on_page_show = (wrapper) => {
	const batch = frappe.get_route()[1];
	batch ? show(wrapper, batch) : search(wrapper);
};

async function search(wrapper) {
	const { page, $results, $input } = wrapper.trace_page;
	page.clear_actions();
	page.set_title(__("Batch Trace"));
	const { message } = await frappe.call({ method: "fdirt.trace.search_batches", args: { text: $input.val() }, type: "GET" });
	$results.html(
		fdirt.table(
			[
				{ label: __("Batch"), get: (r) => `<a href="#" data-batch="${fdirt.esc(r.name)}">${fdirt.esc(r.name)}</a>` },
				{ label: __("Batch code"), get: (r) => fdirt.esc(r.batch_code) },
				{ label: __("Product"), get: (r) => fdirt.esc(r.product_name) },
				{ label: __("Supplier"), get: (r) => fdirt.esc(r.supplier_name) },
				{ label: __("Expiry"), get: (r) => fdirt.date(r.expiry_date) },
				{ label: __("Status"), get: (r) => fdirt.pill(r.status) },
				{ label: __("On hand"), num: 1, get: (r) => `${fdirt.num(r.on_hand)} ${fdirt.esc(r.uom)}` },
			],
			message,
			__("No matching batch was found.")
		)
	);
}

async function show(wrapper, batch) {
	const { page, $results } = wrapper.trace_page;
	const d = await fdirt.trace(batch);
	if (!d) return;
	page.clear_actions();
	page.set_title(`${d.product ? d.product.product_name : ""} ${d.batch.batch_code}`);
	if (fdirt.can_report()) {
		page.set_primary_action(__("Recall report"), () => frappe.new_doc("Recall Report", { batch }));
		page.set_secondary_action(__("Add a note"), () => frappe.new_doc("Investigation Note", { batch }));
	}
	const unit = d.product ? d.product.uom : "";
	const fact = (label, value) => `<div><div class="text-muted">${label}</div><div>${value}</div></div>`;
	const section = (title, html) => `<div class="fdirt-section"><h4>${title}</h4>${html}</div>`;
	const customer = (r) => fdirt.esc(r.customer_name || __("Missing"));
	const gaps = d.missing.length ? `<div class="fdirt-gap"><strong>${__("Incomplete. Don't treat this trace as final:")}</strong><ul>${d.missing.map((m) => `<li>${fdirt.esc(m)}</li>`).join("")}</ul></div>` : "";
	$results.html(`${gaps}
		<div class="fdirt-section" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:16px">
			${fact(__("Batch"), `${fdirt.link("Supplier Batch", d.batch.name)} ${fdirt.pill(d.batch.status)}`)}
			${fact(__("Supplier"), fdirt.esc(d.supplier ? d.supplier.supplier_name : __("Missing")))}
			${fact(__("Expiry date"), fdirt.date(d.batch.expiry_date))}
			${fact(__("Best-before date"), fdirt.date(d.batch.best_before_date))}
			${fact(__("Remaining on hand"), `${fdirt.num(d.totals.on_hand)} ${fdirt.esc(unit)}${d.totals.in_transit ? ` + ${fdirt.num(d.totals.in_transit)} ${__("in transit")}` : ""}`)}
			${fact(__("Sent to customers"), `${fdirt.num(d.totals.dispatched)} ${fdirt.esc(unit)}`)}
		</div>
		${section(__("Remaining stock by location"), fdirt.stock_table(d))}
		${section(__("Customers and orders already supplied"), fdirt.table(
			[
				{ label: __("Customer"), get: customer },
				{ label: __("Order"), get: (r) => (fdirt.can_order() || fdirt.can_report() ? fdirt.link("Customer Order", r.customer_order) : `<span class="text-nowrap">${fdirt.esc(r.customer_order)}</span>`) },
				{ label: __("Dispatched"), get: (r) => fdirt.date(r.dispatch_date) },
				{ label: __("From"), get: (r) => fdirt.esc(r.location_name) },
				{ label: __("Order status"), get: (r) => (r.order_status ? fdirt.pill(r.order_status) : __("Missing")) },
				{ label: __("Quantity"), num: 1, get: (r) => fdirt.num(r.quantity) },
				{ label: __("Returned"), num: 1, get: (r) => fdirt.num(r.returned) },
			],
			d.dispatches,
			d.incomplete ? __("No dispatches are recorded, but the records are incomplete.") : __("No dispatches are recorded for this batch.")
		))}
		${section(__("Outstanding orders holding this batch (not delivered)"), fdirt.table(
			[
				{ label: __("Customer"), get: customer },
				{ label: __("Order"), get: (r) => `<span class="text-nowrap">${fdirt.esc(r.customer_order)}</span>` },
				{ label: __("Delivery date"), get: (r) => fdirt.date(r.delivery_date) },
				{ label: __("Reserved at"), get: (r) => fdirt.esc(r.location_name) },
				{ label: __("Reserved"), num: 1, get: (r) => fdirt.num(r.quantity) },
			],
			d.outstanding,
			__("No open order is holding stock from this batch.")
		))}
		${section(__("Movement history"), fdirt.movement_table(d))}
		${section(__("Investigation notes"), fdirt.table(
			[
				{ label: __("Written"), get: (r) => fdirt.time(r.written_at) },
				{ label: __("By"), get: (r) => fdirt.esc(r.written_by) },
				{ label: __("Note"), get: (r) => fdirt.esc(r.note) },
			],
			d.notes,
			__("No notes yet.")
		))}`);
}
