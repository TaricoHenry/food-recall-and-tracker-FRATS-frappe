// Browser tests on the test site. Uses the Google Chrome that is already installed.
const { defineConfig } = require("@playwright/test");

module.exports = defineConfig({
	testDir: ".",
	workers: 1,
	timeout: 90_000,
	expect: { timeout: 15_000 },
	globalSetup: require.resolve("./setup.js"),
	reporter: [["list"]],
	use: {
		baseURL: process.env.TEST_URL || "http://localhost:8412",
		channel: "chrome",
		viewport: { width: 1360, height: 900 },
		screenshot: "only-on-failure",
		trace: "off",
	},
});
