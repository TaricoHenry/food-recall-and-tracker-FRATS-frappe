frappe.ui.form.on("Stock Adjustment", {
	setup(frm) {
		fdirt.active(frm, "location");
		frm.set_query("corrects", () => ({ filters: { batch: frm.doc.batch || "" } }));
	},
	refresh(frm) {
		fdirt.stamp(frm);
		fdirt.lock(frm);
		if (frm.is_new()) return;
		if (frm.doc.status !== "Pending Approval") return;
		frm.set_intro(__("The quantity has not changed yet. It changes when a manager approves."), "orange");
		if (!fdirt.is_manager()) return;
		const decide = (label, fn) => () =>
			fdirt.ask(frm, {
				title: label,
				fields: [{ fieldname: "note", fieldtype: "Small Text", label: __("Note (optional)") }],
				label,
				method: fdirt.method("Stock Adjustment", fn),
				args: { name: frm.doc.name },
			});
		frm.page.set_primary_action(__("Approve"), decide(__("Approve"), "approve"));
		frm.add_custom_button(__("Reject"), decide(__("Reject"), "reject"));
	},
});
