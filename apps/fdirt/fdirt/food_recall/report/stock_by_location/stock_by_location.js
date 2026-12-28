frappe.query_reports["Stock by Location"] = {
	filters: [
		{ fieldname: "location", label: __("Location"), fieldtype: "Link", options: "Warehouse Location" },
		{ fieldname: "product", label: __("Product"), fieldtype: "Link", options: "Product" },
		{ fieldname: "batch", label: __("Batch"), fieldtype: "Link", options: "Supplier Batch" },
		{ fieldname: "status", label: __("Status"), fieldtype: "Select", options: "\nAvailable\nOn Hold\nRecalled\nExpired\nPast best before" },
	],
};
