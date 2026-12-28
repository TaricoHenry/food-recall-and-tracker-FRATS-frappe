frappe.listview_settings["Customer Order"] = {
	get_indicator: (doc) => [__(doc.status), fdirt.TONES[doc.status] || "gray", `status,=,${doc.status}`],
};
