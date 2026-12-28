frappe.query_reports["Stock Reconciliation"] = {
	filters: [
		{ fieldname: "batch", label: __("Batch"), fieldtype: "Link", options: "Supplier Batch" },
	],
};
