frappe.ui.form.on("Customer Return", {
	setup: (frm) => fdirt.active(frm, "location"),
	refresh(frm) {
		fdirt.stamp(frm);
		fdirt.lock(frm);
		if (frm.is_new()) return;
		if (frm.doc.status !== "In Quarantine") return;
		frm.set_intro(__("In quarantine until a manager decides what happens to it."), "orange");
		if (fdirt.is_manager())
			frm.page.set_primary_action(__("Decide"), () =>
				fdirt.ask(frm, {
					title: __("Decide on the returned stock"),
					fields: [
						{ fieldname: "disposition", fieldtype: "Select", label: __("Decision"), options: ["Return to Stock", "Dispose", "Return to Supplier"], reqd: 1 },
						fdirt.reason(),
					],
					label: __("Save decision"),
					method: "fdirt.orders.decide_return",
					args: { name: frm.doc.name },
				})
			);
	},
});
