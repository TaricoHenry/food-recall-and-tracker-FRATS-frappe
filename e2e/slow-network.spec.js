// NFR-P5: every create, read, update and delete screen on a 10 Mbps connection, five times.
const { test, expect } = require("@playwright/test");
const { App, tag, day } = require("./app");

const RUNS = Number(process.env.RUNS || 5);

test("every screen works within 10 seconds at 10 Mbps", async ({ browser }) => {
	// Covers: NFR-P5
	test.setTimeout(RUNS * 120_000);
	const times = {};
	const timed = async (what, action) => {
		const start = Date.now();
		const result = await action();
		(times[what] ||= []).push((Date.now() - start) / 1000);
		return result;
	};
	for (let run = 0; run < RUNS; run++) {
		const id = tag();
		const context = await browser.newContext(); // an empty cache each time, the slowest case
		context.setDefaultTimeout(30_000);
		const app = new App(await context.newPage());
		const wire = await context.newCDPSession(app.page);
		await wire.send("Network.enable");
		await wire.send("Network.emulateNetworkConditions", { offline: false, latency: 40, downloadThroughput: 10e6 / 8, uploadThroughput: 10e6 / 8 });

		await timed("Sign in and open the app", () => app.login("manager"));
		const add = (what, doctype, values) => timed(`Create ${what}`, () => app.create(doctype, values));
		const product = await add("a product", "Product", { sku: id, product_name: `Rice ${id}`, uom: "Case" });
		await add("a supplier", "Supplier", { supplier_name: `Mill ${id}` });
		await add("a customer", "Customer", { business_name: `Shop ${id}`, phone: "+592 555 0111" });
		await add("a warehouse", "Warehouse Location", { location_name: `North ${id}` });
		await add("a second warehouse", "Warehouse Location", { location_name: `South ${id}` });
		await add("a batch receipt", "Batch Receipt", { supplier: `Mill ${id}`, product: `Rice ${id}`, location: `North ${id}`, quantity: "50", batch_code: id, expiry_date: day(60) });
		const batch = await app.doc("batch");
		await add("a transfer", "Stock Transfer", { batch, from_location: `North ${id}`, to_location: `South ${id}`, quantity: "10" });
		await add("a quarantine", "Stock Action", { action: "Quarantine", batch, location: `North ${id}`, quantity: "2", reason: "Wet" });
		await add("an adjustment", "Stock Adjustment", { batch, location: `North ${id}`, quantity_change: "-1", reason: "Count" });
		await add("a note", "Investigation Note", { batch, note: "Checked" });
		const order = await timed("Create an order", async () => {
			await app.start("Customer Order");
			await app.fill({ customer: `Shop ${id}`, location: `North ${id}`, delivery_date: day(3) });
			if (!(await app.field("lines").locator(".grid-body .rows .grid-row").count())) await app.field("lines").getByRole("button", { name: /Add row/i }).click();
			await app.cell("lines", "product", `Rice ${id}`);
			await app.cell("lines", "quantity", "5");
			return app.save();
		});
		await timed("Confirm an order", async () => {
			await app.press("Confirm order");
			await app.answer("Yes");
			await app.status("Pending");
		});
		await timed("Dispatch an order", async () => {
			await app.press("Dispatch");
			await app.dialog().getByRole("button", { name: "Confirm dispatch" }).click();
			await app.status("Fully Dispatched");
		});
		await add("a recall case", "Recall Case", { batch, location: `North ${id}`, reason: "Smell" });
		await add("a recall report", "Recall Report", { batch });
		await timed("Read: product", () => app.show("Product", product));
		await timed("Update a product", async () => {
			await app.fill({ storage_notes: "Keep dry" });
			await app.save();
		});
		await timed("Read: order", () => app.show("Customer Order", order));
		await timed("Read: batch trace", async () => {
			await app.open(`/desk/batch-trace/${batch}`);
			await expect(app.form()).toContainText(`Shop ${id}`);
		});
		await timed("Read: dashboard", async () => {
			await app.open("/desk/recall-dashboard");
			await expect(app.form()).toContainText("Recall reports");
		});
		await timed("Read: stock report", async () => {
			await app.open(`/desk/query-report/Stock by Location?batch=${batch}`);
			await expect(app.form()).toContainText(id);
		});
		const spare = await app.create("Product", { sku: `${id}-X`, product_name: `Spare ${id}`, uom: "Case" });
		await timed("Delete an unused product", async () => {
			await app.form().getByRole("button", { name: "Menu" }).locator("visible=true").click();
			await app.page.getByText("Delete", { exact: true }).locator("visible=true").first().click();
			await app.dialog().getByRole("button", { name: /^(Yes|Delete)$/ }).click();
			await app.until((n) => frappe.db.exists("Product", n).then((there) => !there), spare);
		});
		await context.close();
	}
	const rows = Object.entries(times).map(([what, t]) => ({ what, runs: t.length, slowest: Math.max(...t) }));
	console.log("RESULT " + JSON.stringify({ test: "P5 every screen at 10 Mbps, 5 runs", rows }));
	expect(rows.filter((r) => r.runs !== RUNS || r.slowest >= 10)).toEqual([]);
});
