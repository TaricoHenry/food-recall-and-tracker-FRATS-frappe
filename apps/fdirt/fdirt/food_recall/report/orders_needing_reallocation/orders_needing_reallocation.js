frappe.query_reports["Orders Needing Reallocation"] = {
	filters: [
		{ fieldname: "location", label: __("Location"), fieldtype: "Link", options: "Warehouse Location" },
	],
};
