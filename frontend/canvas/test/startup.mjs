import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const home = mkdtempSync(join(tmpdir(), "desktop-start-"));
let browser;
try {
  browser = await chromium.launch();
  const page = await browser.newPage();
  page.setDefaultTimeout(8000);
  const errors = [];
  page.on("pageerror", e => errors.push(e.message));
  const start = Date.now();
  const fixture = fileURLToPath(new URL("./report.py", import.meta.url));
  const url = execFileSync(process.env.PYTHON || "python3", [fixture, "--desktop"],
    { cwd: home, encoding: "utf8" }).trim().split("\n").at(-1);
  const snapshot = join(home, ".cache/codex-stats/dashboard.html");
  assert(!existsSync(snapshot));
  let release;
  const blocked = new Promise(resolve => { release = resolve; });
  await page.route("**/refresh", async route => { await blocked; await route.continue(); });
  await page.goto(url);
  await page.locator(".task-board").waitFor();
  console.log("Desktop workspace ready before report (ms)", Date.now() - start);
  await page.locator(".agent-modes").getByText("List").click();
  await page.locator(".agent-rows").getByText(/Codex session parent/).first().waitFor();
  const loading = page.locator(".report-loading");
  await page.locator('[data-view-button="summary"]').click();
  await loading.getByText("Preparing insights").waitFor();
  assert.equal(await loading.locator(".readout").count(), 4);
  await loading.getByText(/sessions indexed/).waitFor();
  await page.setViewportSize({width:390,height:844});
  await page.emulateMedia({reducedMotion:"reduce"});
  await page.waitForFunction(() => {
    const el = document.querySelector(".report-loading");
    return el.scrollWidth <= el.clientWidth && !el.getAnimations({subtree:true}).length;
  });
  await page.setViewportSize({width:1280,height:800});
  await page.locator('[data-view-button="canvas"]').click();
  await loading.waitFor({state:"hidden"});
  const done = page.waitForResponse(r => r.url().endsWith("/refresh"));
  await page.locator('[data-view-button="summary"]').click();
  await loading.waitFor();
  release();
  assert.equal((await done).status(), 200);
  assert(existsSync(snapshot));

  await page.locator('body[data-view="summary"] .usage-summary').first().waitFor();
  assert.deepEqual(errors, []);
} finally {
  await browser?.close();
  rmSync(home, {recursive:true, force:true});
}
