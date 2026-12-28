frappe.query_reports["Recall Summary"] = {
	filters: [
		{ fieldname: "status", label: __("Status"), fieldtype: "Select", options: "\nUnder Investigation\nPending Attention\nConfirmed\nReleased\nReversed" },
		{ fieldname: "batch", label: __("Batch"), fieldtype: "Link", options: "Supplier Batch" },
	],
};
