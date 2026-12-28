const { execFileSync } = require("node:child_process");
const path = require("node:path");

// Starts the test site's web address and gives its users a fresh random password.
module.exports = () => {
	const run = (...args) => execFileSync("docker", ["compose", ...args], { cwd: path.join(__dirname, ".."), encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] });
	run("--profile", "test", "up", "-d", "test-web");
	const out = run("run", "--rm", "--no-deps", "-T", "setup", "bench", "--site", "test.localhost", "execute", "fdirt.tests.load.prepare");
	process.env.TEST_PASSWORD = JSON.parse(out.slice(out.indexOf("{"), out.lastIndexOf("}") + 1)).password;
};
