frappe.query_reports["Batch Movement History"] = {
	filters: [
		{ fieldname: "batch", label: __("Batch"), fieldtype: "Link", options: "Supplier Batch" },
		{ fieldname: "product", label: __("Product"), fieldtype: "Link", options: "Product" },
		{ fieldname: "location", label: __("Location"), fieldtype: "Link", options: "Warehouse Location" },
	],
};
