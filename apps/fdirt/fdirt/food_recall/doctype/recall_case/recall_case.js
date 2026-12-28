frappe.ui.form.on("Recall Case", {
	setup: (frm) => fdirt.active(frm, "location"),
	batch: (frm) => frm.is_new() && show_batch(frm),
	async refresh(frm) {
		fdirt.stamp(frm);
		fdirt.lock(frm);
		const $box = frm.get_field("impact_html").$wrapper.empty();
		if (frm.is_new()) {
			frm.set_intro(__("Saving this puts the batch on hold at every location straight away."), "orange");
			return show_batch(frm);
		}
		const { status, decision, name, batch } = frm.doc;
		const undecided = ["Under Investigation", "Pending Attention"].includes(status) && decision !== "Confirmed";
		const ask = (label, fn, fields, extra) => () => fdirt.ask(frm, { title: label, label, fields, method: "fdirt.recalls." + fn, args: { name }, ...extra });
		if (status === "Pending Attention") frm.set_intro(__("Not complete: the hold failed at {0}. The batch still can't be dispatched.", [fdirt.esc(frm.doc.failed_locations)]), "red");
		if (fdirt.is_manager()) {
			if (undecided) {
				frm.add_custom_button(__("Confirm recall"), ask(__("Confirm recall"), "confirm", [fdirt.reason()], { danger: 1 })).addClass("btn-danger");
				frm.add_custom_button(__("Release batch"), ask(__("Release batch"), "release", [fdirt.reason(), fdirt.evidence()]));
			}
			if (decision === "Confirmed")
				frm.add_custom_button(__("Reverse recall"), ask(__("Reverse recall"), "reverse", [fdirt.reason(), fdirt.evidence()], { note: __("The original recall stays in the history.") }));
			if (status === "Pending Attention")
				frm.add_custom_button(__("Try the hold again"), () => frappe.call({ method: "fdirt.recalls.retry_hold", args: { name }, freeze: true }).then(() => frm.reload_doc()));
		}
		if (fdirt.can_report()) {
			frm.add_custom_button(__("Recall report"), () => frappe.new_doc("Recall Report", { batch, recall_case: name }));
			frm.add_custom_button(__("Add a note"), () => frappe.new_doc("Investigation Note", { batch, recall_case: name }));
		}
		frm.add_custom_button(__("Trace batch"), () => frappe.set_route("batch-trace", batch));

		const [d, hit] = await Promise.all([fdirt.trace(batch), frappe.call({ method: "fdirt.recalls.impact", args: { batch }, type: "GET" }).then((r) => r.message)]);
		$box.html(`
			<div class="fdirt-section"><h4>${__("Stock by location")}</h4>${fdirt.stock_table(d)}</div>
			<div class="fdirt-section"><h4>${__("Decisions")}</h4>${fdirt.table(
				[
					{ label: __("When"), get: (r) => fdirt.time(r.decided_at) },
					{ label: __("Action"), get: (r) => fdirt.esc(__(r.action)) },
					{ label: __("Location"), get: (r) => fdirt.esc(r.location_name) },
					{ label: __("User"), get: (r) => fdirt.esc(r.user) },
					{ label: __("Reason and evidence"), get: (r) => fdirt.esc([r.reason, r.evidence].filter(Boolean).join(" · ")) },
				],
				d.steps.filter((s) => s.recall_case === name),
				__("No decisions yet.")
			)}</div>
			<div class="fdirt-section"><h4>${__("Affected order lines")}</h4>${fdirt.table(
				[
					{ label: __("Order"), get: (r) => (fdirt.can_order() || fdirt.can_report() ? fdirt.link("Customer Order", r.customer_order) : fdirt.esc(r.customer_order)) },
					{ label: __("Line"), num: 1, get: (r) => fdirt.num(r.idx) },
					{ label: __("Customer"), get: (r) => fdirt.esc(r.customer_name) },
					{ label: __("Order status"), get: (r) => fdirt.pill(r.status) },
					{ label: __("Reserved, not sent"), num: 1, get: (r) => fdirt.num(r.reserved) },
					{ label: __("Sent"), num: 1, get: (r) => fdirt.num(r.dispatched) },
				],
				hit.order_lines,
				__("No order uses this batch.")
			)}</div>
			<div class="fdirt-section"><h4>${__("Affected dispatches")}</h4>${fdirt.table(
				[
					{ label: __("Dispatch"), get: (r) => (fdirt.can_order() || fdirt.can_report() ? fdirt.link("Dispatch", r.name) : fdirt.esc(r.name)) },
					{ label: __("Date"), get: (r) => fdirt.date(r.dispatch_date) },
					{ label: __("Order"), get: (r) => fdirt.esc(r.customer_order) },
					{ label: __("Customer"), get: (r) => fdirt.esc(r.customer_name) },
					{ label: __("Quantity"), num: 1, get: (r) => fdirt.num(r.quantity) },
				],
				hit.dispatches,
				__("Nothing from this batch has been sent to a customer.")
			)}</div>
			<div class="fdirt-section"><h4>${__("Movement history")}</h4>${fdirt.movement_table(d)}</div>`);
	},
});

// Before flagging: is this the right batch, and where is it?
async function show_batch(frm) {
	const $box = frm.get_field("impact_html").$wrapper.empty();
	if (!frm.doc.batch) return;
	const d = await fdirt.trace(frm.doc.batch);
	if (!d || d.batch.name !== frm.doc.batch) return;
	$box.html(`<div class="fdirt-section"><h4>${fdirt.esc(d.product ? d.product.product_name : "")}, ${fdirt.esc(d.batch.batch_code)}, ${fdirt.esc(d.supplier ? d.supplier.supplier_name : "")}</h4>${fdirt.stock_table(d)}</div>`);
}
