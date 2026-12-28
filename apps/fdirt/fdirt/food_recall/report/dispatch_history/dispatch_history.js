frappe.query_reports["Dispatch History"] = {
	filters: [
		{ fieldname: "customer", label: __("Customer"), fieldtype: "Link", options: "Customer" },
		{ fieldname: "order", label: __("Order number"), fieldtype: "Link", options: "Customer Order" },
		{ fieldname: "product", label: __("Product"), fieldtype: "Link", options: "Product" },
		{ fieldname: "batch", label: __("Batch"), fieldtype: "Link", options: "Supplier Batch" },
		{ fieldname: "location", label: __("Sent from"), fieldtype: "Link", options: "Warehouse Location" },
		{ fieldname: "from_date", label: __("From"), fieldtype: "Date" },
		{ fieldname: "to_date", label: __("To"), fieldtype: "Date" },
	],
};
