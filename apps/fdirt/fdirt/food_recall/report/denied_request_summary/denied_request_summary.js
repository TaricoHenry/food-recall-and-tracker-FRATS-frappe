frappe.query_reports["Denied Request Summary"] = {
	filters: [
		{ fieldname: "user", label: __("User"), fieldtype: "Data" },
		{ fieldname: "from_date", label: __("From"), fieldtype: "Date" },
		{ fieldname: "to_date", label: __("To"), fieldtype: "Date" },
	],
};
