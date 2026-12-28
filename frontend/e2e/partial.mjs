// Browser-driven PARTIAL approval: a two-file proposal is reviewed in the UI, one file is deselected with its checkbox, the remaining file is signed with the
// real approver tool and uploaded through the UI. Only the selected file may change in the original repository.
// Env: PW_CORE PW_CHROME E2E_USER E2E_PASS E2E_KEYPASS E2E_REPO (original repo dir of the project) E2E_SIGN (frontend/e2e/ptyrun.py) INTERLLM (./interllm); optional E2E_PROJECT (shop) E2E_PROMPT E2E_KEEP (shop/cart.py) E2E_DROP (README.md)
import { createRequire } from "node:module";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { execFileSync } from "node:child_process";
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PW_CORE + "/playwright-core");
const BASE = process.env.E2E_URL || "http://127.0.0.1:8100";
const { E2E_USER: USER, E2E_PASS: PASS, E2E_KEYPASS: KEYPASS, E2E_REPO: REPO, E2E_SIGN: SIGN, INTERLLM: CLI, E2E_PROJECT: PROJECT = "shop", E2E_PROMPT: PROMPT = "Add a method count(self) to Cart in shop/cart.py returning the number of items, and mention it in README.md.", E2E_KEEP: KEEP = "shop/cart.py", E2E_DROP: DROP = "README.md" } = process.env;
const TMP = fs.mkdtempSync(path.join(os.tmpdir(), "partial-")); const read = f => fs.readFileSync(path.join(REPO, f), "utf8");
const must = (c, m) => { if (!c) { console.log("FAIL", m); process.exitCode = 1; throw new Error(m); } else console.log("ok  ", m); };
const browser = await chromium.launch({ executablePath: process.env.PW_CHROME, args: ["--no-sandbox"] });
const page = await (await browser.newContext({ viewport: { width: 1360, height: 860 } })).newPage(); page.on("dialog", d => d.accept());
const api = (p, method = "GET", body) => page.evaluate(async ([p, method, body]) => { const me = await (await fetch("/api/auth/me")).json(); const r = await fetch("/api" + p, { method, headers: { "content-type": "application/json", "x-csrf-token": me.csrf }, body: body ? JSON.stringify(body) : undefined }); return { status: r.status, body: await r.json().catch(() => null) }; }, [p, method, body]);
try {
  await page.goto(BASE); await page.waitForSelector("#u"); await page.fill("#u", USER); await page.fill("#p", PASS); await page.click("button.primary"); await page.waitForSelector("nav a");
  const before = { keep: read(KEEP), drop: read(DROP) };
  await page.goto(BASE + "/#/new"); await page.waitForSelector("#pj"); await page.selectOption("#pj", { label: PROJECT }); await page.fill("#pr", PROMPT); await page.click("button.primary");
  await page.waitForURL(/#\/tasks\//, { timeout: 15000 }); const tid = page.url().split("/tasks/")[1].split(/[?#]/)[0];
  let st; for (let i = 0; i < 600; i++) { st = (await api(`/tasks/${tid}`)).body.state; if (["AWAITING_APPROVAL", "FAILED", "COMPLETED", "BLOCKED"].includes(st)) break; await new Promise(r => setTimeout(r, 1000)); }
  must(st === "AWAITING_APPROVAL", "task reached review (" + st + ")");
  await page.goto(BASE + "/#/review/" + tid); await page.waitForSelector("text=Human approval");
  const boxes = await page.locator('input[type=checkbox][aria-label^="Include "]').count(); must(boxes === 2, "review page shows one checkbox per changed file (" + boxes + ")");
  await page.locator(`input[type=checkbox][aria-label="Include ${DROP}"]`).uncheck();
  must(await page.locator(`input[type=checkbox][aria-label="Include ${KEEP}"]`).isChecked() && !(await page.locator(`input[type=checkbox][aria-label="Include ${DROP}"]`).isChecked()), "only the kept file stays selected");
  must(/partial|Partial|1 of 2|only the selected/i.test(await page.locator("body").innerText()), "the UI says this is a partial approval");
  await page.screenshot({ path: path.join(TMP, "partial-review.png") });
  const pp = (await api(`/tasks/${tid}/proposal?paths=${encodeURIComponent(KEEP)}`)).body; must(pp.changes.length === 1 && pp.changes[0].path === KEEP, "partial proposal contains exactly the selected file");
  const pf = path.join(TMP, "p.json"), af = path.join(TMP, "a.json"); fs.writeFileSync(pf, JSON.stringify(pp));
  execFileSync("python3", [SIGN, "90", `New passphrase=${KEYPASS}`, `Passphrase: *$=${KEYPASS}`, `to APPROVE, anything else cancels: *$=${pp.digest.slice(0, 12)}`, "--", CLI, "approve", "sign", pf, "--original", REPO, "--out", af], { encoding: "utf8", timeout: 120000 });
  must(fs.existsSync(af), "the approver tool produced a signature for the PARTIAL digest");
  await page.setInputFiles('input[type="file"]', af); await page.click("button.primary:has-text('Approve')"); await page.waitForSelector("text=Applied:", { timeout: 30000 });
  must(read(KEEP) !== before.keep && /def /.test(read(KEEP)), "the selected file was changed");
  must(read(DROP) === before.drop, "the deselected file is byte-identical to before");
  const t = (await api(`/tasks/${tid}`)).body; must(!!t, "task still readable after a partial approval (state " + t.state + ")");
  const full = (await api(`/tasks/${tid}/approve`, "POST", { digest: "0".repeat(64), approval: { key_id: "0".repeat(16), issued_at: 1, expires_at: 2, signature: "A".repeat(86) } })); must(full.status >= 400, "the same task cannot be approved again (HTTP " + full.status + ")");
  console.log("screenshot kept in", TMP);
} finally { await browser.close(); }
