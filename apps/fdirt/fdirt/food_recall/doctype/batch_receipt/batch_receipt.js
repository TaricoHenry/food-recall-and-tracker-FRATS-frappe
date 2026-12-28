frappe.ui.form.on("Batch Receipt", {
	setup: (frm) => fdirt.active(frm, "supplier", "product", "location"),
	refresh(frm) {
		fdirt.stamp(frm);
		fdirt.lock(frm);
		if (!frm.is_new()) {
			frm.add_custom_button(__("Open batch"), () => frappe.set_route("Form", "Supplier Batch", frm.doc.batch));
			frm.add_custom_button(__("New receipt"), () => frappe.new_doc("Batch Receipt"));
		}
	},
	async product(frm) {
		if (!frm.doc.product) return;
		const { message } = await frappe.db.get_value("Product", frm.doc.product, "expiry_required");
		frm.set_df_property("expiry_date", "description", cint(message.expiry_required) ? __("Needed for this product. Without it the batch is saved on hold.") : "");
	},
});
