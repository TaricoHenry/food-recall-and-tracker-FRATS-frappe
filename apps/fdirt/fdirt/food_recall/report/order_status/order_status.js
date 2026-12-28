frappe.query_reports["Order Status"] = {
	filters: [
		{ fieldname: "customer", label: __("Customer"), fieldtype: "Link", options: "Customer" },
		{ fieldname: "order", label: __("Order number"), fieldtype: "Link", options: "Customer Order" },
		{ fieldname: "status", label: __("Status"), fieldtype: "Select", options: "\nDraft\nPending\nPartially Dispatched\nFully Dispatched\nCancelled" },
		{ fieldname: "from_date", label: __("Delivery from"), fieldtype: "Date" },
		{ fieldname: "to_date", label: __("Delivery to"), fieldtype: "Date" },
	],
};
