frappe.listview_settings["Recall Report"] = {
	get_indicator: (doc) => [__(doc.status), fdirt.TONES[doc.status] || "gray", `status,=,${doc.status}`],
};
