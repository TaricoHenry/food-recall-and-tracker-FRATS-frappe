frappe.listview_settings["Customer Return"] = {
	get_indicator: (doc) => [__(doc.status), fdirt.TONES[doc.status] || "gray", `status,=,${doc.status}`],
};
