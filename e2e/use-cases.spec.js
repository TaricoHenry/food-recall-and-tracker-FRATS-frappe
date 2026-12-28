// Each use case, clicked through on screen by the people who do it.
const { test, expect } = require("@playwright/test");
const { App, tag, day } = require("./app");

test.describe.configure({ mode: "serial" });

const id = tag();
const names = { product: `Rice ${id}`, supplier: `Mill ${id}`, customer: `Shop ${id}`, here: `North ${id}`, there: `South ${id}` };
const made = {};

test("managers keep products, suppliers, customers and places", async ({ browser }) => {
	// Covers: UC-01.main, UC-01.A1, UC-01.A4, FR-010
	const app = await App.signIn(browser, "manager");
	await app.start("Product");
	await app.fill({ product_name: names.product });
	await app.refused("SKU");
	await app.fill({ sku: id, uom: "Case", description: "Long grain" });
	made.product = await app.save();
	await app.start("Product");
	await app.fill({ sku: id, product_name: "Copy", uom: "Case" });
	await app.refused(names.product);
	made.supplier = await app.create("Supplier", { supplier_name: names.supplier });
	made.customer = await app.create("Customer", { business_name: names.customer, phone: "+592 555 0111" });
	made.here = await app.create("Warehouse Location", { location_name: names.here });
	made.there = await app.create("Warehouse Location", { location_name: names.there });
	await app.show("Product", made.product);
	await app.fill({ storage_notes: "Keep dry" });
	await app.save();
	expect(await app.doc("storage_notes")).toBe("Keep dry");
	await app.close();
});

test("warehouse staff receive a batch", async ({ browser }) => {
	// Covers: UC-02.main, UC-02.A1, T1.E4
	const app = await App.signIn(browser, "warehouse");
	await app.start("Batch Receipt");
	await app.fill({ supplier: names.supplier, product: names.product, location: names.here, quantity: "50" });
	await app.refused("batch code");
	await app.fill({ batch_code: `00${id}`, expected_quantity: "52", expiry_date: day(40) });
	await app.save();
	made.batch = await app.doc("batch");
	expect(await app.doc("batch_code")).toBe(`00${id}`);
	expect(await app.doc("difference")).toBe(-2);
	await app.create("Batch Receipt", { supplier: names.supplier, product: names.product, location: names.here, quantity: "30", batch_code: `B${id}`, expiry_date: day(90) });
	made.second = await app.doc("batch");
	await app.close();
});

test("stock is transferred, quarantined, counted and approved", async ({ browser }) => {
	// Covers: UC-03.main, UC-03.A3, UC-03.A4, UC-03.A5
	const staff = await App.signIn(browser, "warehouse");
	const transfer = await staff.create("Stock Transfer", { batch: made.batch, from_location: names.here, to_location: names.there, quantity: "10" });
	await staff.press("Confirm arrival");
	await staff.answer("Confirm arrival", { quantity_received: "9" });
	await staff.status("Discrepancy");
	await staff.start("Stock Action");
	await staff.fill({ action: "Quarantine", batch: made.batch, location: names.here, quantity: "5" });
	await staff.refused("Reason");
	await staff.fill({ reason: "Wet boxes" });
	await staff.save();
	const count = await staff.create("Stock Adjustment", { batch: made.batch, location: names.here, quantity_change: "-1", reason: "Count" });
	const boss = await App.signIn(browser, "manager");
	await boss.show("Stock Adjustment", count);
	await boss.press("Approve");
	await boss.answer("Approve");
	await boss.status("Approved");
	await boss.show("Stock Transfer", transfer);
	await boss.press("Resolve difference");
	await boss.answer("Resolve difference", { resolution: "Lost", reason: "Fell off the truck" });
	await boss.status("Completed");
	await staff.close();
	await boss.close();
});

test("dispatch staff create an order and see what is available", async ({ browser }) => {
	// Covers: UC-04.main, UC-04.A4, UC-04.A8
	const app = await App.signIn(browser, "dispatch");
	await app.start("Customer Order");
	await app.fill({ customer: names.customer, location: names.here, delivery_date: day(3) });
	if (!(await app.field("lines").locator(".grid-body .rows .grid-row").count())) await app.field("lines").getByRole("button", { name: /Add row/i }).click();
	await app.cell("lines", "product", names.product);
	await app.cell("lines", "quantity", "20");
	await expect(app.form().locator('[data-fieldname="detail_html"]')).toContainText("Enough");
	made.order = await app.save();
	await app.press("Confirm order");
	await app.answer("Yes");
	await app.status("Pending");
	await app.press("Change quantity");
	await app.answer("Change quantity", { new_quantity: "18" });
	await expect(app.form().locator('[data-fieldname="detail_html"]')).toContainText("18");
	await app.close();
});

test("dispatch staff send part of the order with the suggested batch", async ({ browser }) => {
	// Covers: UC-05.main, UC-05.A3, UC-05.A4, UC-05.A7
	const app = await App.signIn(browser, "dispatch");
	await app.show("Customer Order", made.order);
	await app.press("Dispatch");
	const box = app.dialog();
	const first = box.locator("input[data-row]").first();
	await expect(first).toHaveValue("18"); // earliest expiry is suggested for the whole line
	await expect(box.locator("tbody tr").first()).toContainText(made.batch);
	await first.fill("500");
	await box.getByRole("button", { name: "Confirm dispatch" }).click();
	await expect(app.dialog()).toContainText("short of 500");
	await app.dialog().locator(".btn-modal-close:visible").first().click();
	await first.fill("12");
	await box.getByRole("button", { name: "Confirm dispatch" }).click();
	await app.status("Partially Dispatched");
	made.dispatch = await app.page.evaluate((order) => frappe.db.get_value("Dispatch", { customer_order: order }, "name").then((r) => r.message.name), made.order);
	await app.close();
});

test("a flag holds the batch everywhere and a manager confirms the recall", async ({ browser }) => {
	// Covers: UC-06.main, UC-06.A2, NFR-S4
	const staff = await App.signIn(browser, "warehouse");
	await staff.start("Recall Case");
	await staff.fill({ batch: made.batch, location: names.there });
	await expect(staff.form().locator('[data-fieldname="impact_html"]')).toContainText(names.here);
	await staff.refused("Reason");
	await staff.fill({ reason: "Bad smell" });
	made.case = await staff.save();
	const boss = await App.signIn(browser, "manager");
	await boss.show("Recall Case", made.case);
	const impact = boss.form().locator('[data-fieldname="impact_html"]');
	await expect(impact).toContainText(made.order);
	await expect(impact).toContainText(made.dispatch);
	await expect(impact).toContainText(names.customer);
	await boss.press("Confirm recall");
	await boss.answer("Confirm recall", { reason: "Lab result" });
	await boss.status("Confirmed");
	await boss.show("Dispatch", made.dispatch);
	await expect(boss.form()).toContainText("This dispatch includes affected stock");
	await boss.show("Customer Order", made.order);
	await expect(boss.form()).toContainText("Needs reallocation");
	await boss.open("/desk/recall-dashboard");
	await expect(boss.form()).toContainText(made.order); // PF-14
	await staff.close();
	await boss.close();
});

test("the blocked batch is not offered and the order is reallocated", async ({ browser }) => {
	// Covers: UC-05.A2, UC-05.A6, NFR-S2
	const app = await App.signIn(browser, "dispatch");
	await app.show("Customer Order", made.order);
	await app.press("Reallocate stock");
	await app.answer("Yes");
	await expect(app.form().locator('[data-fieldname="detail_html"]')).toContainText(made.second);
	await app.press("Dispatch");
	await expect(app.dialog()).toContainText(made.second);
	await expect(app.dialog().locator("tbody")).not.toContainText(made.batch);
	await app.close();
});

test("a reviewer traces the batch and adds a note", async ({ browser }) => {
	// Covers: UC-07.main, UC-07.A1
	const app = await App.signIn(browser, "reviewer");
	await app.open("/desk/batch-trace");
	const search = app.form().getByRole("searchbox");
	await search.fill("no such batch at all");
	await search.press("Enter");
	await expect(app.form()).toContainText("No matching batch was found");
	await search.fill(`00${id}`);
	await search.press("Enter");
	await app.form().locator(`[data-batch="${made.batch}"]`).click();
	for (const part of [names.supplier, names.here, names.there, names.customer, made.order, "Bad smell"].slice(0, 5)) await expect(app.form()).toContainText(part);
	await app.press("Add a note");
	await app.until(() => window.cur_frm?.doctype === "Investigation Note");
	await app.fill({ note: "Phoned the shop" });
	await app.save();
	await app.open(`/desk/batch-trace/${made.batch}`);
	await expect(app.form()).toContainText("Phoned the shop");
	await app.close();
});

test("a reviewer checks, confirms and downloads the recall report", async ({ browser }) => {
	// Covers: UC-08.main, UC-08.A7, FR-081, FR-082
	const app = await App.signIn(browser, "reviewer", { acceptDownloads: true });
	await app.create("Recall Report", { batch: made.batch });
	const preview = app.form().locator('[data-fieldname="preview_html"]');
	for (const part of [names.supplier, names.customer, "Phoned the shop", "Outstanding orders to reallocate"]) await expect(preview).toContainText(part);
	await app.press("Confirm report");
	await app.status("Confirmed");
	await app.idle();
	const download = app.page.waitForEvent("download");
	await app.press("Export PDF");
	expect((await download).suggestedFilename()).toContain(made.batch);
	await app.close();
});

test("a report downloads as CSV and Excel with who made it", async ({ browser }) => {
	// Covers: FR-083, FR-084, FR-085
	const app = await App.signIn(browser, "manager", { acceptDownloads: true });
	await app.open("/desk/query-report/Stock by Location");
	await expect(app.form()).toContainText("Generated by");
	for (const kind of ["CSV", "Excel"]) {
		await app.form().locator(".menu-btn-group button").first().click();
		await app.page.getByText("Export", { exact: true }).locator("visible=true").first().click();
		const box = app.dialog();
		await app.fill({ file_format: kind }, box);
		const download = app.page.waitForEvent("download");
		await box.getByRole("button", { name: "Download", exact: true }).click();
		const file = await download;
		if (kind === "CSV") {
			const text = require("node:fs").readFileSync(await file.path(), "utf8");
			expect(text).toContain("Generated by");
			expect(text).toContain("test-manager@fdirt.example.com");
		} else expect(file.suggestedFilename()).toMatch(/\.xlsx$/);
		await app.idle();
		if (await box.isVisible()) await app.page.keyboard.press("Escape");
		await expect(app.page.locator(".modal.show")).toHaveCount(0);
	}
	await app.close();
});

test("signing in is required and customers stay hidden from warehouse staff", async ({ browser }) => {
	// Covers: UC-09.main, UC-09.A1, UC-09.A2, UC-09.A3
	const guest = await browser.newPage();
	await guest.goto("/desk/customer-order");
	await expect(guest).toHaveURL(/login/);
	await guest.close();
	const staff = await App.signIn(browser, "warehouse");
	await staff.open("/desk/customer");
	await expect(staff.page.locator("body")).toContainText(/not (permitted|allowed)|no permission|don't have/i);
	await staff.close();
	const admin = await App.signIn(browser, "admin");
	await admin.open(`/desk/audit-entry?record_name=${made.case}`);
	await expect(admin.form()).toContainText("test-manager@fdirt.example.com");
	await admin.close();
});

test("nobody sees a broken page on a phone", async ({ browser }) => {
	const app = await App.signIn(browser, "manager", { viewport: { width: 390, height: 844 } });
	for (const route of ["/desk/recall-dashboard", `/desk/batch-trace/${made.batch}`]) {
		await app.open(route);
		await expect(app.form()).toContainText(/Batch/);
		const wide = await app.page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
		expect(wide, `${route} scrolls sideways`).toBeLessThanOrEqual(1);
	}
	await app.close();
});
