frappe.ui.form.on("Investigation Note", {
	refresh(frm) {
		fdirt.lock(frm);
		if (frm.is_new()) return;
		if (!frm.doc.archived && fdirt.can_report()) archive_button(frm);
	},
});

function archive_button(frm) {
	frm.add_custom_button(__("Archive"), () =>
		fdirt.ask(frm, {
			title: __("Archive"),
			note: __("It leaves the normal lists. Managers can still open it."),
			fields: [fdirt.reason()],
			label: __("Archive"),
			method: "fdirt.recalls.archive",
			args: { doctype: frm.doctype, name: frm.doc.name },
		})
	);
}
