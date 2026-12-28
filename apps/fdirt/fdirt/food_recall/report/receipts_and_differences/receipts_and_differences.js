frappe.query_reports["Receipts and Differences"] = {
	filters: [
		{ fieldname: "supplier", label: __("Supplier"), fieldtype: "Link", options: "Supplier" },
		{ fieldname: "product", label: __("Product"), fieldtype: "Link", options: "Product" },
		{ fieldname: "location", label: __("Location"), fieldtype: "Link", options: "Warehouse Location" },
		{ fieldname: "from_date", label: __("From"), fieldtype: "Date" },
		{ fieldname: "to_date", label: __("To"), fieldtype: "Date" },
		{ fieldname: "only_differences", label: __("Only differences"), fieldtype: "Check" },
	],
};
