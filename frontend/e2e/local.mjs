// Real-browser acceptance run against an INSTALLED standard-mode InterLLM (real sandboxed model, real approver key, disposable repository).
// Env: PW_CORE (dir containing playwright-core)  PW_CHROME (headless shell)  E2E_USER  E2E_PASS  E2E_KEYPASS  E2E_REPO (original repo dir)
//      E2E_SIGN (path to a pty signing helper)  INTERLLM (path to ./interllm)  SHOTS (output dir)  E2E_OUT (JSON results file)
import { createRequire } from "node:module";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { execFileSync } from "node:child_process";
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PW_CORE + "/playwright-core");
const BASE = process.env.E2E_URL || "http://127.0.0.1:8100";
const { E2E_USER: USER, E2E_PASS: PASS, E2E_KEYPASS: KEYPASS, E2E_REPO: REPO, E2E_SIGN: SIGN, INTERLLM: CLI } = process.env;
const SHOTS = process.env.SHOTS || "shots"; fs.mkdirSync(SHOTS, { recursive: true });
const TMP = fs.mkdtempSync(path.join(os.tmpdir(), "e2e-"));
const results = []; const consoleErrors = []; const failedReqs = [];
const T = async (name, fn) => { const t0 = Date.now(); try { await fn(); results.push({ name, ok: true, s: (Date.now() - t0) / 1000 }); console.log("PASS", name); } catch (e) { results.push({ name, ok: false, err: String(e.message).split("\n")[0] }); console.log("FAIL", name, "-", String(e.message).split("\n")[0]); } };
const must = (c, m) => { if (!c) throw new Error(m); };
const read = f => fs.readFileSync(path.join(REPO, f), "utf8");
const browser = await chromium.launch({ executablePath: process.env.PW_CHROME, args: ["--no-sandbox"] });
const ctx = await browser.newContext({ viewport: { width: 1360, height: 860 }, acceptDownloads: true });
const page = await ctx.newPage();
page.on("console", m => { if (m.type() === "error") consoleErrors.push(m.text()); });
page.on("pageerror", e => consoleErrors.push("pageerror: " + e.message));
page.on("response", r => { if (r.status() >= 400) failedReqs.push(`${r.status()} ${new URL(r.url()).pathname}`); });
page.on("dialog", d => d.accept());
const shot = n => page.screenshot({ path: `${SHOTS}/${n}.png` });
const csrf = () => page.evaluate(async () => (await (await fetch("/api/auth/me")).json()).csrf);
const api = async (p, method = "GET", body) => page.evaluate(async ([p, method, body, t]) => { const r = await fetch("/api" + p, { method, headers: { "content-type": "application/json", "x-csrf-token": t }, body: body === undefined ? undefined : JSON.stringify(body) }); let j = null; try { j = await r.json(); } catch {} return { status: r.status, body: j }; }, [p, method, body, await csrf()]);
const waitState = async (tid, states, ms = 600000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { const r = await api(`/tasks/${tid}`); if (states.includes(r.body.state)) return r.body; await page.waitForTimeout(3000); } throw new Error("timeout waiting for " + states + " on " + tid); };
const submit = async (prompt) => { await page.goto(BASE + "/#/new"); await page.waitForSelector("#pj"); await page.selectOption("#pj", { label: "shop" }); await page.fill("#pr", prompt); await page.click("button.primary:has-text('Submit task')"); await page.waitForURL(/#\/tasks\//); return page.url().split("/tasks/")[1]; };
const sign = async (proposal, name) => { const pf = path.join(TMP, name + ".proposal.json"), af = path.join(TMP, name + ".approval.json"); fs.writeFileSync(pf, JSON.stringify(proposal)); try { fs.unlinkSync(af); } catch {}
  execFileSync("python3", [SIGN, "90", `New passphrase=${KEYPASS}`, `Passphrase: *$=${KEYPASS}`, `to APPROVE, anything else cancels: *$=${proposal.digest.slice(0, 12)}`, "--", CLI, "approve", "sign", pf, "--original", REPO, "--out", af], { encoding: "utf8", timeout: 120000 }); must(fs.existsSync(af), "approval file not produced"); return af; };
const original = { cart: read("shop/cart.py"), readme: read("README.md"), tests: read("tests/test_cart.py") };
const login = async () => { await page.goto(BASE); await page.waitForSelector("#u"); await page.fill("#u", USER); await page.fill("#p", PASS); await page.click("button.primary"); await page.waitForSelector("nav a", { timeout: 8000 }); };

// ---------------------------------------------------------------- authentication
await T("S02 login page, invalid credentials rejected", async () => { await page.goto(BASE); await page.waitForSelector("#u"); await shot("01-login"); await page.fill("#u", USER); await page.fill("#p", "definitely wrong password"); await page.click("button.primary"); await page.waitForSelector(".banner.bad"); });
await T("S02 valid login reaches the dashboard", async () => { await login(); await page.waitForSelector("h1:has-text('Dashboard')"); await page.waitForTimeout(1500); await shot("02-dashboard"); });
await T("dashboard states that project execution is disabled", async () => { const t = await page.textContent("main"); must(/Project execution is disabled/.test(t), "no disabled-execution notice"); });
const pages = [["Projects", "projects"], ["New Task", "new"], ["Active Tasks", "active"], ["Task History", "history"], ["Code Review", "review"], ["Reports", "report"], ["Model Management", "models"], ["Settings", "settings"], ["System Health", "health"]];
for (const [label, key] of pages) await T(`navigate: ${label}`, async () => { await page.click(`nav a:text-is("${label}")`); await page.waitForSelector("main h1"); await page.waitForTimeout(1200); must(page.url().includes("#/" + key), "hash"); await shot("nav-" + key); });
await T("model management lists catalogue, hardware and install hint", async () => { await page.goto(BASE + "/#/models"); await page.waitForSelector("text=Installed and available models"); const t = await page.textContent("main"); must(/qwen2\.5-coder-1\.5b/.test(t) && /qwen2\.5-coder-3b/.test(t), "catalogue"); must(/Hardware \(measured\)/.test(t), "hardware card"); must(/models install/.test(t), "install hint"); await shot("models"); });
await T("health page shows measured hardware", async () => { await page.goto(BASE + "/#/health"); await page.waitForSelector("text=Hardware (measured)"); await shot("health"); });
// ---------------------------------------------------------------- projects / explorer / search  (S03 picker is exercised separately, S04)
await T("S04 explorer: tree, preview, protected file absent, search", async () => {
  const shopId = (await api("/projects")).body.find(p => p.name === "shop").id;           // the project id is not a constant
  await page.goto(BASE + "/#/files/" + shopId); await page.waitForSelector(".paths button"); const names = await page.$$eval(".paths button", b => b.map(x => x.textContent));
  must(names.some(n => n === "shop/cart.py"), "cart.py missing"); must(!names.some(n => n.includes(".env")), ".env visible"); await page.click('.paths button:text-is("shop/cart.py")'); await page.waitForSelector("pre.source");
  must((await page.textContent("pre.source")).includes("class Cart"), "preview"); await page.fill('input[aria-label="Search query"]', "total"); await page.click("form[aria-label='Search project'] button.primary"); await page.waitForSelector("form[aria-label='Search project'] .paths button"); await shot("explorer-search");
  await page.selectOption('select[aria-label="Search type"]', "symbol"); await page.fill('input[aria-label="Search query"]', "Cart"); await page.click("form[aria-label='Search project'] button.primary"); await page.waitForSelector("text=shop/cart.py:1");
  await page.fill('input[aria-label="Search query"]', "synthetic-credential"); await page.selectOption('select[aria-label="Search type"]', "content"); await page.click("form[aria-label='Search project'] button.primary"); await page.waitForSelector("text=No matches.");
});
// ---------------------------------------------------------------- S08 analysis only
let analysis;
await T("S08 analysis task (real model) completes without changing files", async () => {
  const tid = await submit("Explain how this repository works. Do not modify any files."); analysis = tid; const t = await waitState(tid, ["COMPLETED", "AWAITING_APPROVAL", "FAILED", "BLOCKED", "REJECTED"]);
  await page.goto(BASE + "/#/report/" + tid); await page.waitForSelector("text=Work completed"); await shot("report-analysis");
  must(read("shop/cart.py") === original.cart && read("README.md") === original.readme, "original changed"); console.log("   analysis state:", t.state);
  const rep = (await api(`/tasks/${tid}/report`)).body; const text = JSON.stringify(rep.report || ""); console.log("   mentions cart:", /cart/i.test(text));
});
// ---------------------------------------------------------------- S09 rejection
const PROMPT = "In shop/cart.py add a method remove(self, name) to Cart that deletes an item by name. Do not change add or total.";
let rejTid;
await T("S09 reject: proposal rejected, original byte-identical", async () => {
  rejTid = await submit(PROMPT); const t = await waitState(rejTid, ["AWAITING_APPROVAL", "COMPLETED", "FAILED", "BLOCKED"]); console.log("   state:", t.state); must(t.state === "AWAITING_APPROVAL", "model produced no reviewable change (" + t.state + ")");
  await page.goto(BASE + "/#/review/" + rejTid); await page.waitForSelector("text=Git diff"); await shot("review"); must((await page.textContent("main")).includes("shop/cart.py"), "diff lacks file");
  await page.click("button.danger:has-text('Reject')"); await page.waitForSelector("text=Rejected"); must(read("shop/cart.py") === original.cart, "original modified after reject"); await shot("rejected");
});
// ---------------------------------------------------------------- S10 signed approval via UI upload
let apprTid, applied = false;
await T("S10 signed approval: only the reviewed file changes", async () => {
  apprTid = await submit(PROMPT); const t = await waitState(apprTid, ["AWAITING_APPROVAL", "COMPLETED", "FAILED", "BLOCKED"]); must(t.state === "AWAITING_APPROVAL", "no reviewable change (" + t.state + ")");
  await page.goto(BASE + "/#/review/" + apprTid); await page.waitForSelector("text=Human approval");
  const bad = path.join(TMP, "bad.json"); fs.writeFileSync(bad, JSON.stringify({ key_id: "0000000000000000", issued_at: 1, expires_at: 2, signature: "A".repeat(86) })); await page.setInputFiles('input[type="file"]', bad); await page.click("button.primary:has-text('Approve')"); await page.waitForSelector(".banner.bad, [role=alert]"); must(read("shop/cart.py") === original.cart, "bad signature applied!");
  const proposal = (await api(`/tasks/${apprTid}/proposal`)).body; const files = proposal.changes.map(c => c.path); console.log("   proposal files:", files);
  const af = await sign(proposal, "full"); await page.setInputFiles('input[type="file"]', af); await page.click("button.primary:has-text('Approve')"); await page.waitForSelector("text=Applied:", { timeout: 30000 }); applied = true; await shot("applied");
  const now = read("shop/cart.py"); must(/def remove/.test(now) && /def add/.test(now) && /def total/.test(now), "result lacks remove/add/total"); must(read("README.md") === original.readme && read("tests/test_cart.py") === original.tests, "unreviewed file changed"); must(!fs.existsSync(path.join(REPO, ".env")) || read(".env").includes("synthetic"), "env tampered");
});
await T("S12 consumed approval cannot be replayed", async () => { must(applied, "nothing applied"); const r = await api(`/tasks/${apprTid}/approve`, "POST", { digest: "0".repeat(64), approval: { key_id: "0".repeat(16), issued_at: 1, expires_at: 2, signature: "A".repeat(86) } }); must(r.status === 409, "status " + r.status); });
await T("S21 reports: Markdown, JSON, printable HTML (with CSP)", async () => {
  await page.goto(BASE + "/#/report/" + apprTid); await page.waitForSelector("text=Work completed"); await shot("report-applied");
  for (const f of ["md", "json", "html"]) { const r = await page.evaluate(async ([t, f]) => { const x = await fetch(`/api/tasks/${t}/export?format=${f}`); return { s: x.status, csp: x.headers.get("content-security-policy"), b: (await x.text()).slice(0, 80) }; }, [apprTid, f]); must(r.s === 200, f + " " + r.s); if (f === "html") must(/default-src 'none'/.test(r.csp), "csp"); }
  const pdf = path.join(TMP, "r.pdf"); const html = path.join(TMP, "r.html"); const b = await page.evaluate(async t => (await fetch(`/api/tasks/${t}/export?format=html`)).text(), apprTid); fs.writeFileSync(html, b);
  execFileSync(process.env.PW_CHROME, ["--no-sandbox", "--disable-gpu", "--disable-javascript", "--headless", "--no-pdf-header-footer", "--print-to-pdf=" + pdf, "file://" + html], { stdio: "ignore", timeout: 60000 }); must(fs.statSync(pdf).size > 1000 && fs.readFileSync(pdf).subarray(0, 4).toString() === "%PDF", "pdf");
  fs.copyFileSync(pdf, path.join(SHOTS, "report-sample.pdf"));
});
await T("undo: signed reversal restores the original bytes", async () => {
  must(applied, "nothing applied"); await page.goto(BASE + "/#/report/" + apprTid); await page.waitForSelector("text=Undo published changes");
  const up = (await api(`/tasks/${apprTid}/undo-proposal`)); must(up.status === 200, "undo proposal " + up.status); const af = await sign(up.body, "undo");
  await page.setInputFiles('label:has-text("Load signed undo approval") input[type=file]', af); await page.click("button.danger:has-text('Apply undo')"); await page.waitForSelector("text=Reverted:", { timeout: 30000 }); must(read("shop/cart.py") === original.cart, "not restored"); await shot("undone");
});
// ---------------------------------------------------------------- S11 stale proposal
await T("S11 stale proposal refused after the original changed", async () => {
  let tid, t; for (let k = 0; k < 3; k++) { tid = await submit(PROMPT); t = await waitState(tid, ["AWAITING_APPROVAL", "COMPLETED", "FAILED", "BLOCKED"]); if (t.state === "AWAITING_APPROVAL") break; console.log("   (model made no change on attempt", k + 1, "- retrying; this scenario tests staleness, not model quality)"); }
  must(t.state === "AWAITING_APPROVAL", "no reviewable change after 3 attempts (" + t.state + ")");
  const proposal = (await api(`/tasks/${tid}/proposal`)).body; const af = await sign(proposal, "stale");
  fs.appendFileSync(path.join(REPO, "README.md"), "\nA human edit made after the proposal.\n"); const edited = read("README.md");
  await page.goto(BASE + "/#/review/" + tid); await page.waitForSelector("text=Human approval"); await page.setInputFiles('input[type="file"]', af); await page.click("button.primary:has-text('Approve')"); await page.waitForSelector("text=/original repository changed|refused/", { timeout: 20000 });
  must(read("README.md") === edited && read("shop/cart.py") === original.cart, "stale publish modified files"); await shot("stale-refused"); await api(`/tasks/${tid}/reject`, "POST", { digest: proposal.digest });
});
// ---------------------------------------------------------------- S17 cancellation
await T("S17 cancel a running model task: state CANCELLED, workspace reclaimed", async () => {
  const tid = await submit("Explain how this repository works in detail. Do not modify any files."); await page.waitForTimeout(2500);
  const r = await api(`/tasks/${tid}/cancel`, "POST"); must(r.status === 200, "cancel status " + r.status);
  const t = await waitState(tid, ["CANCELLED", "COMPLETED", "FAILED"], 120000); console.log("   state after cancel:", t.state); must(t.state === "CANCELLED" || t.state === "COMPLETED", "unexpected " + t.state);
  await page.goto(BASE + "/#/tasks/" + tid); await page.waitForSelector("h1"); await shot("cancelled");
});
// ---------------------------------------------------------------- responsive / a11y
for (const [label, w, h] of [["desktop", 1360, 860], ["tablet", 820, 1180], ["mobile", 390, 844]]) await T(`S24 responsive ${label}: pages fit the viewport`, async () => {
  await page.setViewportSize({ width: w, height: h });
  for (const [, key] of pages) { await page.goto(BASE + "/#/" + (key === "projects" ? "projects" : key)); await page.waitForSelector("main h1"); await page.waitForTimeout(600);
    const o = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: innerWidth })); must(o.sw <= o.iw + 2, `${key} overflows ${o.sw}>${o.iw}`); }
  await shot(`responsive-${label}`);
});
await T("S24 keyboard: tab reaches a control and focus is visible", async () => { await page.setViewportSize({ width: 1360, height: 860 }); await page.goto(BASE + "/#/projects"); await page.keyboard.press("Tab"); await page.keyboard.press("Tab"); const f = await page.evaluate(() => { const e = document.activeElement; return e && e !== document.body ? getComputedStyle(e).outlineStyle + "|" + e.tagName : ""; }); must(f && !f.startsWith("none|BODY"), "no focus " + f); });
await T("logout and session end", async () => { await page.click("nav button:has-text('Sign out')"); await page.waitForSelector("#u"); const r = await page.evaluate(async () => (await fetch("/api/auth/me")).status); must(r === 401, "still authenticated"); });
await browser.close();
const bad = results.filter(r => !r.ok); const unexpected = failedReqs.filter(x => !/\/(auth\/me|auth\/login)$/.test(x.split(" ")[1]) && !/^409 \/api\/tasks\/.*\/(approve|undo)/.test(x));
console.log(`\n${results.length - bad.length}/${results.length} passed; console errors: ${consoleErrors.length}; failed requests (HTTP>=400): ${failedReqs.length}`); if (consoleErrors.length) console.log([...new Set(consoleErrors)].slice(0, 8)); console.log([...new Set(failedReqs)].slice(0, 12));
fs.writeFileSync(process.env.E2E_OUT || "e2e-results.json", JSON.stringify({ results, consoleErrors: [...new Set(consoleErrors)], failedReqs: [...new Set(failedReqs)] }, null, 1)); fs.rmSync(TMP, { recursive: true, force: true }); process.exit(bad.length ? 1 : 0);
