import os

app_name = "fdirt"
app_title = "Food Recall Tracker"
app_publisher = "FDIRT"
app_description = "Food distributor inventory and recall tracker"
app_email = "admin@example.com"
app_license = "mit"
app_logo_url = "/assets/fdirt/logo.svg"

add_to_apps_screen = [
	{
		"name": "fdirt",
		"logo": "/assets/fdirt/logo.svg",
		"title": "Food Recall Tracker",
		"route": "/desk/recall-dashboard",
	}
]

# The file time in the address makes browsers fetch a changed script at once.
_script = os.path.join(os.path.dirname(__file__), "public", "js", "fdirt.js")
app_include_js = [f"/assets/fdirt/js/fdirt.js?v={int(os.path.getmtime(_script))}"]

after_install = "fdirt.install.after_install"
after_migrate = "fdirt.install.after_migrate"

# Every 401/403 answer is written to the Denied Request log.
after_request = ["fdirt.access.log_denied_request"]

# Every change to these records is written to Audit Entry in the same transaction (FR-094).
_audited = [
	"Product",
	"Supplier",
	"Warehouse Location",
	"Customer",
	"User",
	"User Access",
	"Supplier Batch",
	"Batch Receipt",
	"Stock Transfer",
	"Stock Adjustment",
	"Stock Action",
	"Customer Order",
	"Dispatch",
	"Customer Return",
	"Recall Case",
	"Recall Report",
	"Investigation Note",
]
doc_events = {
	doctype: {
		"after_insert": "fdirt.audit.on_created",
		"on_update": "fdirt.audit.on_changed",
		"on_trash": "fdirt.audit.on_deleted",
	}
	for doctype in _audited
}

permission_query_conditions = {
	"Audit Entry": "fdirt.audit.query_conditions",
	"Investigation Note": "fdirt.recalls.note_query_conditions",
	"Recall Report": "fdirt.recalls.report_query_conditions",
}
has_permission = {
	"Audit Entry": "fdirt.audit.has_permission",
	"Investigation Note": "fdirt.recalls.archived_has_permission",
	"Recall Report": "fdirt.recalls.archived_has_permission",
}

scheduler_events = {
	"hourly": ["fdirt.orders.flag_orders_needing_reallocation"],
	"daily_long": ["fdirt.maintenance.backup"],
}

override_whitelisted_methods = {"frappe.desk.query_report.export_query": "fdirt.reports.export_query"}
