frappe.ui.form.on("Recall Report", {
	setup: (frm) => frm.set_query("recall_case", () => ({ filters: { batch: frm.doc.batch || "" } })),
	async refresh(frm) {
		fdirt.lock(frm);
		const $box = frm.get_field("preview_html").$wrapper.empty();
		if (frm.is_new()) return;
		const { name, status } = frm.doc;
		const call = (fn) => frappe.call({ method: "fdirt.reports." + fn, args: { name }, freeze: true }).then(() => frm.reload_doc());
		if (frm.doc.incomplete) frm.set_intro(__("Incomplete. The missing sections are listed at the top of the report."), "red");
		if (status === "Draft" && fdirt.can_report()) {
			frm.page.set_primary_action(__("Confirm report"), () => call("confirm"));
			frm.add_custom_button(__("Refresh figures"), () => call("refresh"));
		}
		if (status === "Confirmed") frm.page.set_primary_action(__("Export PDF"), () => export_pdf(frm));
		if (!frm.doc.archived && fdirt.can_report()) archive_button(frm);
		const { message } = await frappe.call({ method: "fdirt.reports.preview", args: { name }, type: "GET" });
		$box.html(`<div class="fdirt-scroll" style="border:1px solid var(--border-color);border-radius:8px;padding:16px;background:#fff">${message}</div>`);
	},
});

// Success is only shown once the whole file has arrived.
async function export_pdf(frm) {
	frappe.dom.freeze(__("Creating the PDF"));
	try {
		const response = await fetch("/api/method/fdirt.reports.export_pdf", {
			method: "POST",
			headers: { "Content-Type": "application/json", Accept: "application/json", "X-Frappe-CSRF-Token": frappe.csrf_token },
			body: JSON.stringify({ name: frm.doc.name }),
		});
		if (!response.ok || !(response.headers.get("content-type") || "").includes("pdf")) {
			const body = await response.json().catch(() => ({}));
			const sent = JSON.parse(body._server_messages || "[]").map((m) => JSON.parse(m).message);
			throw new Error(sent.join(" ") || __("The server could not create the file."));
		}
		const url = URL.createObjectURL(await response.blob());
		const a = Object.assign(document.createElement("a"), { href: url, download: `recall-report-${frm.doc.batch}-${frm.doc.name}.pdf` });
		a.click();
		setTimeout(() => URL.revokeObjectURL(url), 10000);
		frappe.show_alert({ message: __("PDF exported"), indicator: "green" });
		frm.reload_doc();
	} catch (e) {
		frappe.msgprint({ title: __("Export failed"), indicator: "red", message: `${fdirt.esc(e.message)}<br>${__("The report is unchanged. You can try again.")}` });
	} finally {
		frappe.dom.unfreeze();
	}
}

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
