const ORDER = "fdirt.orders.";

frappe.ui.form.on("Customer Order", {
	setup(frm) {
		fdirt.active(frm, "customer", "location");
		frm.set_query("product", "lines", () => ({ filters: { disabled: 0 } }));
	},
	location: (frm) => show_details(frm),
	validate(frm) {
		// Tab at the end of a line adds an empty one. Drop those instead of asking for their details.
		const filled = (frm.doc.lines || []).filter((l) => l.product || l.quantity);
		if (filled.length && filled.length < frm.doc.lines.length) {
			frm.doc.lines = filled;
			filled.forEach((l, i) => (l.idx = i + 1));
			frm.refresh_field("lines");
		}
	},
	refresh(frm) {
		const { status, name } = frm.doc;
		const open = ["Pending", "Partially Dispatched"].includes(status);
		if (!frm.is_new() && status !== "Draft") {
			["customer", "location", "lines"].forEach((f) => frm.set_df_property(f, "read_only", 1));
			if (!open) fdirt.lock(frm);
		}
		show_details(frm);
		const blocked = (frm.doc.__onload || {}).blocked || [];
		const recalled = (frm.doc.__onload || {}).recalled || [];
		if (recalled.length && !blocked.length) frm.set_intro(__("This order includes affected stock.") + " " + recalled.map(fdirt.esc).join(" "), "red");
		if (blocked.length) frm.set_intro(__("Needs reallocation.") + " " + blocked.map(fdirt.esc).join(" "), "red");
		else if (frm.doc.needs_reallocation) frm.set_intro(__("Needs reallocation.") + " " + fdirt.esc(frm.doc.reallocation_reason), "red");
		if (frm.is_new() || !fdirt.can_order()) return;

		const act = (fn, question) => () =>
			frappe.confirm(question, () =>
				frappe.call({ method: ORDER + fn, args: { order: name }, freeze: true }).then(() => frm.reload_doc())
			);
		if (status === "Draft" && !frm.is_dirty())
			frm.add_custom_button(__("Confirm order"), act("confirm", __("Confirm this order and reserve the stock that is available?"))).addClass("btn-primary");
		if (open) {
			frm.add_custom_button(__("Dispatch"), () => dispatch_dialog(frm)).addClass("btn-primary");
			frm.add_custom_button(__("Reallocate stock"), act("reallocate", __("Release blocked batches and reserve eligible ones?")));
			frm.add_custom_button(__("Change quantity"), () => quantity_dialog(frm));
		}
		if (["Draft", "Pending"].includes(status))
			frm.add_custom_button(__("Cancel order"), act("cancel", __("Cancel this order and release its reserved stock?")));
	},
});

frappe.ui.form.on("Customer Order Line", {
	product: (frm) => show_details(frm),
	quantity: (frm) => show_details(frm),
	lines_remove: (frm) => show_details(frm),
});

// What could be reserved right now, shown while the order is typed and until it is confirmed.
async function show_availability(frm, $box) {
	const lines = (frm.doc.lines || []).filter((l) => l.product).map((l) => ({ product: l.product, quantity: l.quantity }));
	const hint = `<p class="text-muted">${__("A draft does not reserve stock. Save it, then confirm the order.")}</p>`;
	const asked = (frm.availability_asked = (frm.availability_asked || 0) + 1);
	if (!frm.doc.location || !lines.length || !fdirt.can_order()) return $box.html(hint);
	const { message } = await frappe.call({ method: ORDER + "check_availability", args: { location: frm.doc.location, lines } });
	if (asked !== frm.availability_asked) return; // a newer change is already being checked
	$box.html(`<div class="fdirt-section"><h4>${__("Available now")}</h4>${fdirt.table(
		[
			{ label: __("Product"), get: (r) => fdirt.esc(r.product_name) },
			{ label: __("Ordered"), num: 1, get: (r) => fdirt.num(r.ordered) },
			{ label: __("Available"), num: 1, get: (r) => fdirt.num(r.available) },
			{ label: __("Result"), get: (r) => (!r.available ? fdirt.pill(__("None available, order can't be confirmed"), "red") : r.short ? fdirt.pill(__("{0} would be unallocated", [fdirt.num(r.short)]), "orange") : fdirt.pill(__("Enough"), "green")) + (r.blocked.length ? `<div class="text-muted">${r.blocked.map(fdirt.esc).join("<br>")}</div>` : "") },
		],
		message,
		""
	)}</div>${hint}`);
}

function quantity_dialog(frm) {
	const label = (l) => `${l.idx}. ${l.product} (${__("ordered")} ${l.quantity}, ${__("dispatched")} ${l.dispatched_qty})`;
	const lines = frm.doc.lines;
	const d = fdirt.ask(frm, {
		title: __("Change a quantity"),
		note: __("Lowering a quantity frees the stock reserved for it."),
		fields: [
			{ fieldname: "order_line", fieldtype: "Select", label: __("Line"), options: lines.map((l) => ({ value: l.name, label: label(l) })), default: lines[0].name, reqd: 1 },
			{ fieldname: "new_quantity", fieldtype: "Float", label: __("New quantity"), reqd: 1 },
		],
		label: __("Change quantity"),
		method: ORDER + "change_quantity",
		args: { order: frm.doc.name },
	});
	return d;
}

async function dispatch_dialog(frm) {
	const { message: o } = await frappe.call({ method: ORDER + "dispatch_options", args: { order: frm.doc.name }, type: "GET" });
	const request_id = frappe.utils.get_random(24);
	const rows = o.lines.flatMap((l) => l.batches.map((b) => ({ ...b, ...{ order_line: l.order_line, line: l } })));
	const blocked = o.blocked.length ? `<div class="fdirt-gap">${o.blocked.map(fdirt.esc).join("<br>")}</div>` : "";
	const groups = o.lines
		.map((l) => {
			const mine = rows.map((r, i) => ({ r, i })).filter((x) => x.r.order_line === l.order_line);
			return `<div class="fdirt-section"><h4>${fdirt.esc(l.product_name)}: ${fdirt.num(l.outstanding)} ${__("outstanding")}</h4>${fdirt.table(
				[
					{ label: __("Batch"), get: (x) => `${fdirt.esc(x.r.batch)} <span class="text-muted">${fdirt.esc(x.r.batch_code)}</span>` },
					{ label: __("Expiry"), get: (x) => fdirt.date(x.r.expiry_date) },
					{ label: __("Can send"), num: 1, get: (x) => fdirt.num(x.r.can_send) },
					{ label: __("Send now"), num: 1, get: (x) => `<input type="number" min="0" step="any" class="form-control input-xs text-right" style="width:96px;display:inline-block" data-row="${x.i}" aria-label="${__("Quantity to send from")} ${fdirt.esc(x.r.batch)}" value="${flt(x.r.suggested, 3) || ""}">` },
				],
				mine,
				__("No eligible batch has stock here.")
			)}</div>`;
		})
		.join("");
	const d = new frappe.ui.Dialog({
		title: __("Dispatch {0}", [frm.doc.name]),
		size: "large",
		fields: [
			{ fieldname: "dispatch_date", fieldtype: "Date", label: __("Dispatch date"), default: frappe.datetime.get_today(), reqd: 1 },
			{ fieldname: "body", fieldtype: "HTML", options: blocked + `<p class="text-muted">${__("Batches are listed in the order they should be used. Change the quantities to match what was really sent.")}</p>` + groups },
		],
		primary_action_label: __("Confirm dispatch"),
		primary_action({ dispatch_date }) {
			const allocations = d.$wrapper
				.find("input[data-row]")
				.toArray()
				.filter((el) => flt(el.value))
				.map((el) => {
					const r = rows[el.dataset.row];
					return { order_line: r.order_line, batch: r.batch, location: r.location, quantity: flt(el.value) };
				});
			if (!allocations.length) return frappe.msgprint(__("Enter a quantity for at least one batch."));
			d.disable_primary_action();
			frappe
				.call({ method: ORDER + "dispatch", args: { order: frm.doc.name, allocations, dispatch_date, request_id }, freeze: true })
				.then(({ message }) => {
					d.hide();
					frappe.show_alert({ message: message.already_recorded ? __("Already recorded as {0}", [message.dispatch]) : __("Dispatch {0} recorded", [message.dispatch]), indicator: "green" });
					frm.reload_doc();
				})
				.always(() => d.enable_primary_action());
		},
	});
	d.show();
}

async function show_details(frm) {
	const $box = frm.get_field("detail_html").$wrapper.empty();
	if (frm.is_new() || frm.doc.status === "Draft") return show_availability(frm, $box);
	const name = frm.doc.name;
	const [reserved, dispatches, places] = await Promise.all([
		frappe.db.get_list("Stock Reservation", { filters: { customer_order: name }, fields: ["batch", "location", "product", "product.product_name", "quantity"], limit: 200 }),
		frappe.db.get_list("Dispatch", { filters: { customer_order: name }, fields: ["name", "dispatch_date", "dispatched_by"], order_by: "creation", limit: 200 }),
		frappe.db.get_list("Warehouse Location", { fields: ["name", "location_name"], limit: 0 }),
	]);
	const place = (id) => fdirt.link("Warehouse Location", id, (places.find((p) => p.name === id) || {}).location_name);
	const sent = (await Promise.all(dispatches.map((d) => frappe.db.get_doc("Dispatch", d.name)))).flatMap((d) => d.allocations.map((a) => ({ ...a, d })));
	$box.html(`
		<div class="fdirt-section"><h4>${__("Reserved")}</h4>${fdirt.table(
			[
				{ label: __("Batch"), get: (r) => fdirt.link("Supplier Batch", r.batch) },
				{ label: __("Product"), get: (r) => fdirt.link("Product", r.product, r.product_name) },
				{ label: __("Location"), get: (r) => place(r.location) },
				{ label: __("Quantity"), num: 1, get: (r) => fdirt.num(r.quantity) },
			],
			reserved,
			__("Nothing is reserved.")
		)}</div>
		<div class="fdirt-section"><h4>${__("Dispatched")}</h4>${fdirt.table(
			[
				{ label: __("Dispatch"), get: (r) => fdirt.link("Dispatch", r.d.name) },
				{ label: __("Date"), get: (r) => fdirt.date(r.d.dispatch_date) },
				{ label: __("Batch"), get: (r) => fdirt.link("Supplier Batch", r.batch) },
				{ label: __("From"), get: (r) => place(r.location) },
				{ label: __("Quantity"), num: 1, get: (r) => fdirt.num(r.quantity) },
				{ label: __("Recorded by"), get: (r) => fdirt.esc(r.d.dispatched_by) },
			],
			sent,
			__("Nothing has been dispatched.")
		)}</div>`);
}
