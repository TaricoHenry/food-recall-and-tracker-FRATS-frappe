frappe.listview_settings["Stock Adjustment"] = {
	get_indicator: (doc) => [__(doc.status), fdirt.TONES[doc.status] || "gray", `status,=,${doc.status}`],
};
