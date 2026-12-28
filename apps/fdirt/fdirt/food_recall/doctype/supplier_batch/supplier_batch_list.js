frappe.listview_settings["Supplier Batch"] = {
	get_indicator: (doc) => [__(doc.status), fdirt.TONES[doc.status] || "gray", `status,=,${doc.status}`],
};
