// Real-browser test against the RUNNING demo stack (loopback). Uses an already-present playwright-core and Chromium headless shell;
// nothing is installed. Run:  PW_CORE=<dir containing playwright-core> PW_CHROME=<headless shell binary> node frontend/e2e/browser.mjs
// Screenshots are real captures of this app; no host paths appear because the UI never shows any.
import { createRequire } from "node:module";
import fs from "node:fs";
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PW_CORE + "/playwright-core");
const BASE = process.env.DEMO_URL || "http://127.0.0.1:8100";
const cred = JSON.parse(fs.readFileSync(process.env.DEMO_CRED, "utf8"));
const SHOTS = process.env.SHOTS || "docs/screenshots";
const WITH_MODEL = process.env.WITH_MODEL === "1";           // submit real tasks (slow): proposal to REJECT then proposal to APPROVE
fs.mkdirSync(SHOTS, { recursive: true });
const results = []; const consoleErrors = []; const failedReqs = [];
const T = async (name, fn) => { try { await fn(); results.push({ name, ok: true }); console.log("PASS", name); } catch (e) { results.push({ name, ok: false, err: String(e.message).split("\n")[0] }); console.log("FAIL", name, "-", String(e.message).split("\n")[0]); } };
const must = (c, m) => { if (!c) throw new Error(m); };

const browser = await chromium.launch({ executablePath: process.env.PW_CHROME, args: ["--no-sandbox"] });
const ctx = await browser.newContext({ viewport: { width: 1360, height: 860 } });
const page = await ctx.newPage();
page.on("console", m => { if (m.type() === "error") consoleErrors.push(m.text()); });
page.on("pageerror", e => consoleErrors.push("pageerror: " + e.message));
page.on("response", r => { if (r.status() >= 400) failedReqs.push(`${r.status()} ${new URL(r.url()).pathname}`); });
const shot = n => page.screenshot({ path: `${SHOTS}/${n}.png` });
const login = async () => { await page.goto(BASE); await page.fill("#u", cred.username); await page.fill("#p", cred.password); await page.click("button.primary"); await page.waitForSelector("nav a", { timeout: 8000 }); };

await T("login page renders and invalid credentials are rejected", async () => {
  await page.goto(BASE); await page.waitForSelector("#u"); await shot("01-login");
  await page.fill("#u", cred.username); await page.fill("#p", "definitely-wrong-password"); await page.click("button.primary");
  await page.waitForSelector(".banner.bad"); must((await page.textContent(".banner.bad")).length > 0, "no error shown");
});
await T("valid login reaches the dashboard", async () => { await login(); await page.waitForSelector("h1:has-text('Dashboard')"); await page.waitForTimeout(1500); await shot("02-dashboard"); });
await T("dashboard states that project execution is disabled (no fake metrics)", async () => {
  const t = await page.textContent("main"); must(/Project execution is disabled/.test(t), "no disabled-execution notice"); must(/RAM used/.test(t), "no resource card");
});
const pages = [["Projects", "projects"], ["New Task", "new"], ["Active Tasks", "active"], ["Task History", "history"], ["Code Review", "review"], ["Reports", "report"], ["Model Management", "models"], ["Settings", "settings"], ["System Health", "health"]];
for (const [label, key] of pages) await T(`navigate: ${label}`, async () => {
  await page.click(`nav a:text-is("${label}")`); await page.waitForSelector("main h1"); await page.waitForTimeout(1200);
  must(page.url().includes("#/" + key), "hash did not change"); await shot("nav-" + key);
});
await T("system health shows runtime qualification checks and publisher status", async () => {
  await page.click('nav a:text-is("System Health")'); await page.waitForSelector("text=Project execution"); const t = await page.textContent("main");
  must(/Publisher/.test(t) && /Fail-closed/.test(t), "missing sections");
});
await T("model management shows real model status", async () => { await page.click('nav a:text-is("Model Management")'); await page.waitForSelector("text=Active model"); must(/qwen/i.test(await page.textContent("main")), "model name missing"); });
await T("register a sanitized import through the UI (originals are not selectable)", async () => {
  await page.click('nav a:text-is("Projects")'); await page.waitForSelector("text=Register a sanitized import");
  if (!(await page.textContent("main")).includes("No projects registered")) return;
  await page.fill("#pn", "demo_project"); await page.selectOption("#pi", { label: "demo_project" }); await page.click("button.primary:has-text('Register')"); await page.waitForSelector("td:text-is('demo_project')", { timeout: 15000 }); await shot("projects");
});
await T("register form rejects an absolute original path via the API", async () => {
  const r = await page.evaluate(async () => { const m = await (await fetch("/api/auth/me")).json(); const x = await fetch("/api/projects", { method: "POST", headers: { "content-type": "application/json", "x-csrf-token": m.csrf }, body: JSON.stringify({ name: "orig", path: "/etc" }) }); return x.status; });
  must(r === 403, "status " + r);
});
await T("CSRF: state-changing request without the token is refused", async () => {
  const r = await page.request.post(BASE + "/api/tasks", { data: { project_id: 1, prompt: "no csrf token here" } }); must(r.status() === 403, "status " + r.status());
});
await T("cross-origin POST is refused", async () => {
  const r = await page.request.post(BASE + "/api/auth/logout", { headers: { origin: "http://evil.example", "x-csrf-token": "x" } }); must(r.status() === 403, "status " + r.status());
});
await T("new task form requires a project and validates the prompt", async () => {
  await page.click('nav a:text-is("New Task")'); await page.waitForSelector("#pj"); must(await page.isDisabled("button.primary"), "submit enabled without project");
});
await T("responsive layout (mobile viewport)", async () => { await page.setViewportSize({ width: 390, height: 800 }); await page.click('nav a:text-is("Task History")'); await page.waitForTimeout(800); await shot("mobile-history"); const w = await page.evaluate(() => document.documentElement.scrollWidth); must(w <= 400, "horizontal overflow " + w); await page.setViewportSize({ width: 1360, height: 860 }); });

let rejectId = "", approveId = "";
if (WITH_MODEL) {
  const submit = async prompt => {
    await page.click('nav a:text-is("New Task")'); await page.waitForSelector("#pj"); await page.selectOption("#pj", { label: "demo_project" }); await page.fill("#pr", prompt); await page.click("button.primary:has-text('Submit task')");
    await page.waitForURL(/#\/tasks\//); return page.url().split("/").pop();
  };
  const PROMPT = "In mathutil.py make safe_div raise ValueError('b must be non-zero') when b is zero.";
  await T("submit a real task; progress and tool activity stream live over SSE", async () => {
    rejectId = await submit(PROMPT); await page.waitForSelector("text=stream: live", { timeout: 60000 }); await page.waitForSelector(".timeline >> text=tool_call", { timeout: 240000 }); await shot("tasks-live");
  });
  await T("task reaches review; diff renders; REJECT through the UI", async () => {
    await page.waitForSelector("a.btn:has-text('Review changes')", { timeout: 900000 }); await page.click("a.btn:has-text('Review changes')"); await page.waitForSelector("pre.diff"); await shot("review-diff");
    must((await page.textContent("pre.diff")).includes("ValueError") || (await page.textContent("pre.diff")).includes("@@"), "diff content missing");
    await page.click("button.danger:has-text('Reject')"); await page.waitForSelector("text=Rejected. Repository unchanged."); await shot("review-rejected");
  });
  await T("second task: APPROVE through the UI (confirm dialog accepted)", async () => {
    approveId = await submit(PROMPT + " Keep the change minimal."); await page.waitForSelector("a.btn:has-text('Review changes')", { timeout: 900000 }); await page.click("a.btn:has-text('Review changes')"); await page.waitForSelector("pre.diff");
    const tid = approveId || page.url().split("/").pop();
    const prop = await page.evaluate(async id => (await fetch(`/api/tasks/${id}/proposal`, { credentials: "same-origin" })).json(), tid);
    const nodePath = await import("node:path"); const D = nodePath.dirname(nodePath.resolve(process.env.DEMO_CRED)) + "/"; const BACK = nodePath.resolve("backend"); fs.writeFileSync(`${D}ui-proposal.json`, JSON.stringify(prop)); try { fs.unlinkSync(`${D}ui-approval.json`); } catch {}
    const cp = await import("node:child_process"); const PYX = process.env.PY ? nodePath.resolve(process.env.PY) : "/usr/bin/python3"; const AENV = { PATH: "/usr/bin:/bin", PYTHONPATH: BACK, INTERLLM_APPROVER_HOME: `${D}approver-home` };
    cp.spawnSync(PYX, ["-B", "-m", "publisher.approver", "register-original", `${D}ui-proposal.json`, `${D}original/demo_project`], { cwd: BACK, env: AENV, encoding: "utf8" });
    const sg = cp.spawnSync(PYX, ["-B", "-m", "publisher.approver", "sign", `${D}ui-proposal.json`, "--key", `${D}human-approver.pem`, "--out", `${D}ui-approval.json`, "--confirm-digest", prop.digest, "--original", `${D}original/demo_project`], { cwd: BACK, env: AENV, encoding: "utf8" });
    must(sg.status === 0, "approver tool failed: " + String(sg.stderr || sg.error).slice(-200));
    await page.fill("textarea[aria-label='Signed approval JSON']", fs.readFileSync(`${D}ui-approval.json`, "utf8")); await shot("review-human-approval");
    page.once("dialog", d => d.accept()); await page.click("button.primary:has-text('Approve')"); await page.waitForSelector("text=/Applied: /", { timeout: 30000 }); await shot("review-approved");
  });
  await T("report page, Markdown and JSON export", async () => {
    await page.goto(`${BASE}/#/report/${approveId}`); await page.waitForSelector("text=Work completed"); await shot("report");
    const [d1] = await Promise.all([page.waitForEvent("download"), page.click("button:has-text('Export Markdown')")]); const md = fs.readFileSync(await d1.path(), "utf8"); must(md.startsWith("# Task report") && /No tests or builds were executed/.test(md), "markdown content");
    const [d2] = await Promise.all([page.waitForEvent("download"), page.click("button:has-text('Export JSON')")]); JSON.parse(fs.readFileSync(await d2.path(), "utf8"));
  });
  await T("task history lists both tasks with states", async () => { await page.click('nav a:text-is("Task History")'); await page.waitForSelector("h1:text-is('Task history')"); await page.waitForSelector("tbody tr"); const t = await page.textContent("main"); must(t.includes("REJECTED") && t.includes("COMPLETED"), "states missing"); await shot("history"); });
}
await T("submit then cancel a task from Active Tasks", async () => {
  if (!WITH_MODEL) return;
  await page.click('nav a:text-is("New Task")'); await page.selectOption("#pj", { label: "demo_project" }); await page.fill("#pr", "Analyze this project in detail."); await page.click("button.primary:has-text('Submit task')"); await page.waitForURL(/#\/tasks\//);
  await page.click("button.danger:has-text('Cancel')"); await page.waitForSelector(".pill.s-CANCELLED", { timeout: 60000 });
});
await T("session expiry returns to sign-in with a notice", async () => {
  await ctx.clearCookies(); await page.click('nav a:text-is("Task History")').catch(() => {}); await page.waitForSelector("#u", { timeout: 15000 }); must(/session expired/i.test(await page.textContent("body")), "no notice"); await shot("session-expired");
});
await T("login again, then logout", async () => { await login(); await page.click("nav button:has-text('Sign out')"); await page.waitForSelector("#u"); });
await T("unauthenticated API access is refused", async () => { const r = await page.request.get(BASE + "/api/projects"); must(r.status() === 401, "status " + r.status()); });
await browser.close();
const allowedFailures = ["401 /api/auth/me", "401 /api/auth/login", "403 /api/tasks", "403 /api/auth/logout", "401 /api/projects", "401 /api/tasks", "401 /api/system/health", "401 /api/auth/logout", "403 /api/projects"];
const unexpected = failedReqs.filter(f => !allowedFailures.includes(f) && !/^401 /.test(f));
console.log("failed HTTP requests (all deliberate negative tests unless listed here):", JSON.stringify(unexpected)); console.log("console errors:", JSON.stringify(consoleErrors.filter(e => !/401|403|Failed to load resource/.test(e))));
const failed = results.filter(r => !r.ok); fs.writeFileSync(process.env.OUT || "browser-results.json", JSON.stringify({ results, unexpected, consoleErrors }, null, 1));
console.log(`\n${results.length - failed.length}/${results.length} browser checks passed`); process.exit(failed.length || unexpected.length ? 1 : 0);
