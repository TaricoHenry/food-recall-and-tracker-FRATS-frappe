frappe.ui.form.on("Supplier Batch", {
	async refresh(frm) {
		frm.disable_save();
		if (frm.is_new()) return;
		const go = (doctype, values) => () => frappe.new_doc(doctype, values);
		const batch = frm.doc.name;
		frm.page.set_primary_action(__("Trace batch"), () => frappe.set_route("batch-trace", batch));
		if (fdirt.can_flag()) frm.add_custom_button(__("Flag an issue"), go("Recall Case", { batch })).addClass("btn-danger");
		if (fdirt.can_report()) frm.add_custom_button(__("Recall report"), go("Recall Report", { batch }));
		if (fdirt.can_stock()) {
			frm.add_custom_button(__("Transfer"), go("Stock Transfer", { batch }), __("Stock"));
			frm.add_custom_button(__("Adjust quantity"), go("Stock Adjustment", { batch }), __("Stock"));
			frm.add_custom_button(__("Quarantine, damage or hold"), go("Stock Action", { batch }), __("Stock"));
		}
		if (fdirt.is_manager())
			frm.add_custom_button(__("Correct dates"), () =>
				fdirt.ask(frm, {
					title: __("Correct the batch dates"),
					fields: [
						{ fieldname: "expiry_date", fieldtype: "Date", label: __("Expiry date"), default: frm.doc.expiry_date },
						{ fieldname: "best_before_date", fieldtype: "Date", label: __("Best-before date"), default: frm.doc.best_before_date },
						fdirt.reason(),
					],
					label: __("Save dates"),
					method: "fdirt.recalls.correct_dates",
					args: { batch },
				})
			);
		if (frm.doc.needs_correction) frm.set_intro(__("On hold: this product needs an expiry date and none was recorded."), "orange");
		else if (frm.doc.status === "Recalled") frm.set_intro(__("Recalled. No stock from this batch can be dispatched."), "red");
		else if (frm.doc.status === "On Hold") frm.set_intro(__("On hold at every location until a manager decides."), "orange");

		const d = await fdirt.trace(batch);
		const receipts = fdirt.table(
			[
				{ label: __("Receipt"), get: (r) => fdirt.link("Batch Receipt", r.name) },
				{ label: __("Received"), get: (r) => fdirt.date(r.received_date) },
				{ label: __("Delivery reference"), get: (r) => fdirt.esc(r.delivery_reference || "–") },
				{ label: __("Location"), get: (r) => fdirt.esc(r.location_name) },
				{ label: __("Quantity"), num: 1, get: (r) => fdirt.num(r.quantity) },
				{ label: __("Recorded by"), get: (r) => fdirt.esc(r.received_by) },
			],
			d.receipts,
			__("No receipts are recorded.")
		);
		frm.get_field("summary_html").$wrapper.html(`
			<div class="fdirt-section"><h4>${__("Stock by location")}</h4>${fdirt.stock_table(d)}</div>
			<div class="fdirt-section"><h4>${__("Receipts")}</h4>${receipts}</div>
			<div class="fdirt-section"><h4>${__("Movement history")}</h4>${fdirt.movement_table(d)}</div>`);
	},
});
