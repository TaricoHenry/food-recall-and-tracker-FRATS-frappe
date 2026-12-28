frappe.ui.form.on("Stock Action", {
	setup: (frm) => fdirt.active(frm, "location"),
	refresh(frm) {
		fdirt.stamp(frm);
		fdirt.lock(frm);
		if (!frm.is_new()) return;
		if (!fdirt.is_manager()) frm.set_df_property("action", "options", ["Quarantine", "Mark Damaged", "Hold at Location"]);
	},
	action(frm) {
		const releasing = ["Release from Quarantine", "Release Location Hold"].includes(frm.doc.action);
		const holding = ["Hold at Location", "Release Location Hold"].includes(frm.doc.action);
		frm.toggle_reqd("evidence", releasing);
		frm.toggle_reqd("quantity", !holding);
	},
});
