// Small helpers that work the app the way a person does.
const { expect } = require("@playwright/test");

const tag = () => Math.random().toString(36).slice(2, 8).toUpperCase();
const day = (offset) => new Date(Date.now() + offset * 86400000).toLocaleDateString("en-GB").replace(/\//g, "-"); // 31-12-2026, as the app shows dates
const slug = (doctype) => doctype.toLowerCase().replace(/ /g, "-");

class App {
	constructor(page) {
		this.page = page;
	}

	static async signIn(browser, who, options = {}) {
		const context = await browser.newContext(options);
		const app = new App(await context.newPage());
		await app.login(who);
		return app;
	}

	async login(who, password = process.env.TEST_PASSWORD) {
		await this.page.goto("/login");
		await this.page.locator("#login_email").fill(`test-${who}@fdirt.example.com`);
		await this.page.locator("#login_password").fill(password);
		await this.page.getByRole("button", { name: "Continue", exact: true }).click();
		await this.page.waitForURL(/\/desk/, { timeout: 60_000 });
		await this.until(() => window.frappe?.boot && window.cur_page);
	}

	async open(route) {
		await this.page.evaluate((r) => frappe.set_route(r), route);
		await this.idle();
	}

	async idle() {
		await this.until(() => !frappe.request?.ajax_count && !document.querySelector("#freeze.in"));
	}

	// Checks 10 times a second, also while the window is in the background.
	until(check, value) {
		return this.page.waitForFunction(check, value, { polling: 100 });
	}

	form() {
		return this.page.locator(".page-container:visible").last();
	}

	field(name, scope) {
		return (scope || this.form()).locator(`.frappe-control[data-fieldname="${name}"]:visible`).first();
	}

	async start(doctype) {
		await this.page.evaluate((d) => frappe.new_doc(d), doctype);
		await this.until((d) => window.cur_frm?.doctype === d && cur_frm.is_new(), doctype);
		await this.idle();
		if (await this.page.locator(".modal.show .modal-footer .btn-secondary, .modal.show .custom-actions button").first().isVisible().catch(() => false)) {
			await this.page.getByRole("button", { name: /Edit Full Form/ }).click();
			await this.idle();
		}
	}

	async fill(values, scope) {
		for (const [name, value] of Object.entries(values)) {
			const field = this.field(name, scope);
			await field.waitFor();
			const select = field.locator("select");
			if (await select.count()) {
				await select.selectOption(value);
			} else if ((await field.getAttribute("data-fieldtype")) === "Link") {
				await field.locator("input").first().click();
				await field.locator("input").first().fill(value);
				await field.locator(`[role="option"]`, { hasText: value }).first().click();
			} else {
				const box = field.locator("input, textarea").first();
				await box.fill(String(value));
				await box.press("Tab");
			}
			await this.idle();
		}
	}

	// Presses Save and waits for the server's answer. Returns the record's number.
	async save() {
		await this.page.getByRole("button", { name: "Save", exact: true }).locator("visible=true").first().click();
		await this.until(() => window.cur_frm && !cur_frm.is_new() && !cur_frm.is_dirty());
		await this.idle();
		return this.page.evaluate(() => cur_frm.doc.name);
	}

	async refused(text) {
		await this.page.getByRole("button", { name: "Save", exact: true }).locator("visible=true").first().click();
		await this.message(text);
	}

	async message(text) {
		const box = this.page.locator(".modal.show").last();
		await expect(box).toContainText(text);
		await box.locator(".btn-modal-close:visible").first().click();
		await expect(box).toBeHidden();
	}

	async create(doctype, values) {
		await this.start(doctype);
		await this.fill(values);
		return this.save();
	}

	async press(name) {
		await this.form().getByRole("button", { name, exact: true }).locator("visible=true").first().click();
	}

	dialog() {
		return this.page.locator(".modal.show").last();
	}

	async answer(button, values = {}) {
		const box = this.dialog();
		await expect(box).toBeVisible();
		await this.page.waitForTimeout(300); // Bootstrap's opening animation
		await this.fill(values, box);
		await box.getByRole("button", { name: button, exact: true }).click();
		await expect(box).toBeHidden();
		await this.idle();
	}

	// A cell in a form's table. Click it first: Frappe shows the input only then.
	async cell(table, column, value) {
		const row = this.field(table).locator(".grid-body .rows .grid-row").first();
		const cell = row.locator(`.grid-static-col[data-fieldname="${column}"]`);
		await cell.click();
		await cell.locator("input").pressSequentially(value);
		if ((await cell.getAttribute("data-fieldtype")) === "Link") await this.page.locator('[role="option"]:visible', { hasText: value }).first().click();
		else await cell.locator("input").press("Tab");
		await this.idle();
	}

	doc(field) {
		return this.page.evaluate((f) => cur_frm.doc[f], field);
	}

	async status(value) {
		await this.until((v) => window.cur_frm?.doc.status === v, value);
		await this.page.waitForTimeout(300); // the server also announces the change, which reloads the form once more
		await this.idle();
	}

	async show(doctype, name) {
		await this.open(`/desk/${slug(doctype)}/${name}`);
		await this.until((n) => window.cur_frm?.doc?.name === n, name);
		await this.idle();
	}

	async close() {
		await this.page.context().close();
	}
}

module.exports = { App, tag, day, slug };
