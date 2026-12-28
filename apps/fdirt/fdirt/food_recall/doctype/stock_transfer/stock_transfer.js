frappe.ui.form.on("Stock Transfer", {
	setup: (frm) => fdirt.active(frm, "to_location", "from_location"),
	refresh(frm) {
		fdirt.stamp(frm);
		fdirt.lock(frm);
		if (frm.is_new()) return;
		if (frm.doc.status === "In Transit" && fdirt.can_stock()) {
			frm.page.set_primary_action(__("Confirm arrival"), () =>
				fdirt.ask(frm, {
					title: __("Confirm what arrived"),
					note: __("{0} were sent. Only the quantity you confirm becomes available.", [frm.doc.quantity]),
					fields: [{ fieldname: "quantity_received", fieldtype: "Float", label: __("Quantity that arrived"), default: frm.doc.quantity, reqd: 1 }],
					label: __("Confirm arrival"),
					method: fdirt.method("Stock Transfer", "receive"),
					args: { name: frm.doc.name },
				})
			);
		}
		if (frm.doc.status === "Discrepancy") {
			frm.set_intro(__("{0} still unaccounted for. A manager needs to record what happened.", [frm.doc.quantity_unresolved]), "red");
			if (fdirt.is_manager())
				frm.page.set_primary_action(__("Resolve difference"), () =>
					fdirt.ask(frm, {
						title: __("Resolve difference of {0}", [frm.doc.quantity_unresolved]),
						fields: [
							{ fieldname: "resolution", fieldtype: "Select", label: __("What happened"), options: ["Received Late", "Returned to Source", "Damaged", "Lost"], reqd: 1 },
							fdirt.reason(),
						],
						label: __("Resolve difference"),
						method: fdirt.method("Stock Transfer", "resolve"),
						args: { name: frm.doc.name },
					})
				);
		}
	},
});
