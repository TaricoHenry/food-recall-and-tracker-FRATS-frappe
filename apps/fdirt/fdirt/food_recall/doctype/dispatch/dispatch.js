frappe.ui.form.on("Dispatch", {
	refresh(frm) {
		fdirt.lock(frm);
		if (frm.is_new()) {
			frm.disable_save();
			return frm.set_intro(__("Open the customer order and choose Dispatch. It suggests which batches to send."), "blue");
		}
		const recalled = (frm.doc.__onload || {}).recalled || [];
		if (recalled.length) frm.set_intro(__("This dispatch includes affected stock.") + " " + recalled.map(fdirt.esc).join(" "), "red");
		frm.add_custom_button(__("Open order"), () => frappe.set_route("Form", "Customer Order", frm.doc.customer_order));
		if (fdirt.can_order())
			frm.add_custom_button(__("Record a return"), () =>
				frappe.new_doc("Customer Return", { dispatch: frm.doc.name, batch: frm.doc.allocations[0].batch, location: frm.doc.allocations[0].location })
			);
	},
});
