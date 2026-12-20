import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const home = mkdtempSync(join(tmpdir(), "canvas-test-"));
let browser;
try {
  const fixture = fileURLToPath(new URL("./report.py", import.meta.url));
  const report = execFileSync(process.env.PYTHON || "python3", [fixture, "--snapshot"], {
    cwd: home, encoding: "utf8",
  }).trim().split("\n").at(-1);
  assert.match(report, /^file:/);
  assert(!readFileSync(new URL(report), "utf8").includes("PRIVATE-SYNTHETIC"));

  browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1280, height: 850 } });
  page.setDefaultTimeout(5000);
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  page.on("request", req => { if (/^https?:/.test(req.url())) errors.push(req.url()); });
  const button = name => page.getByRole("button", {name, exact: true});
  const tab = name => page.locator('[data-view-button="' + name + '"]').click();
  const card = page.locator(".session-card").filter({ hasText: "Codex session parent" });
  const waitFrame = () => page.evaluate(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))));
  // ResizeObserver and React Flow can take several frames after a remount.
  const waitForY = async y => page.waitForFunction(expected => {
    const node = document.querySelector('[data-id="session:codex:parent"] .session-card');
    const pane = document.querySelector(".canvas-flow");
    return node && pane && Math.abs(node.getBoundingClientRect().y - pane.getBoundingClientRect().y - expected) < 3;
  }, y);
  await page.goto(report);
  assert.equal(await page.locator("body").getAttribute("data-view"), "summary");
  await button("Settings").click();
  await page.getByLabel("Overview layout").selectOption("numbers");
  assert.equal(await page.locator("body").getAttribute("data-layout"), "numbers");
  await page.getByLabel("Overview layout").selectOption("standard");
  await button("Close").click();
  await button("Share").click();
  await button("PNG card or README badge").click();
  await page.locator("#dismiss").click();
  await button("Explorer").click();
  await page.locator("#request-index summary").click();
  await page.locator("#request-index tbody").getByText("#2", {exact:true}).first().waitFor();
  await page.getByLabel("Filter dashboard rows").fill("#2");
  await page.locator("#request-index tbody").getByText("#1", {exact:true}).first().waitFor({state:"hidden"});
  assert.match(await page.locator("#request-index tbody").innerText(), /#2/);
  await page.getByLabel("Filter dashboard rows").fill("");
  await button("Analytics").click();
  await page.locator("[data-insights]").click();
  await page.getByLabel("Compare by").selectOption("model");
  assert.match(await page.locator("#findings").innerText(), /sessions/);
  await page.getByLabel("Compare within project").selectOption({label:"app"});
  const badge = page.waitForEvent("download");
  await button("Save badge").click();
  assert(!readFileSync(await (await badge).path(),"utf8").includes("app"));
  await button("Present privately").click();
  assert(!await page.locator(".page").isVisible());
  await button("End presentation").click();
  await page.locator('[data-action="toggle-export"]').click();
  const jpg = page.waitForEvent("download");
  await page.locator('[data-jpg="summary-card"]').click();
  assert.equal(readFileSync(await (await jpg).path()).readUInt16BE(),0xffd8);
  const pdf = await page.pdf();
  assert.equal(pdf.subarray(0,4).toString(),"%PDF");
  await tab("canvas");
  await card.waitFor();
  const shellBox = await page.locator(".canvas-shell").boundingBox();
  assert(shellBox.width >= 1260, "Canvas should use the full browser width");
  assert(shellBox.height > 740, "Canvas should fill the available browser height");
  // A horizontal connector has a zero-height DOM bounding box.
  const edge = page.locator(".react-flow__edge-path").first();
  await edge.waitFor({state: "attached"});
  assert(await edge.evaluate(path => path.getTotalLength() > 0 && getComputedStyle(path).stroke !== "none"));
  assert.equal(await page.locator(".session-card").count(), 3);
  assert.equal(await page.locator(".session-card.status-done").count(), 1);
  const groups = await page.locator(".project-group").evaluateAll(items => items.map(el => {
    const label = el.querySelector(".project-label");
    const {left,right} = el.getBoundingClientRect();
    return {name:label.textContent, color:getComputedStyle(label).color,
      size:parseFloat(getComputedStyle(label).fontSize), left, right};
  }));
  assert.equal(groups.length, 2);
  assert.notEqual(groups[0].color, groups[1].color);
  assert(groups.every(group => group.size >= 22));
  assert(groups[1].left - groups[0].right >= 50, "Projects should have room between them");
  const project = card.locator(".session-project");
  assert.equal(await project.innerText(), "app");
  assert.equal(await project.evaluate(el => getComputedStyle(el).color), groups.find(g=>g.name==="app").color);
  assert.match(await card.innerText(), /4.2k tokens/);
  await card.click();
  assert.match(await card.innerText(), /Tree /);
  await page.getByRole("tab", {name:"Tools"}).click();
  await page.getByLabel("Session event").press("End");
  assert.match(await page.locator(".replay").first().innerText(), /child task/);
  await page.locator(".inspector-parent").click();
  assert.match(await page.locator(".inspector-head").innerText(), /Codex session child task/);
  await page.getByRole("tab", {name:"Tools"}).click();
  assert.match(await page.locator(".inspector-tool").innerText(), /exec_command/);
  await page.keyboard.press("Escape");
  await page.locator(".canvas-inspector").waitFor({state:"hidden"});

  await waitFrame();
  const pos = await card.boundingBox();
  const top = (await page.locator(".canvas-flow").boundingBox()).y;
  await page.mouse.move(pos.x + 40, pos.y + 70);
  await page.mouse.down();
  await page.mouse.move(pos.x + 50, pos.y + 160, {steps: 12});
  await page.mouse.up();
  await waitFrame();
  const moved = await card.boundingBox();
  assert(moved.y > pos.y + 65, "Unpinned cards must drag");
  await tab("stats");
  await tab("canvas");
  await card.waitFor();
  await waitFrame();
  await waitForY(moved.y - top);
  await page.waitForFunction(() => Object.keys(JSON.parse(localStorage.getItem("codex-stats-canvas-layout-v1") || "{}").positions || {}).length);
  await page.reload();
  await tab("canvas");
  await card.waitFor();
  await waitFrame();
  await waitForY(moved.y - top);
  await button("Auto layout").click();
  await waitFrame();
  await waitForY(pos.y - top);
  await button("Undo layout").click();
  await waitFrame();
  await waitForY(moved.y - top);
  await button("Minimap").click();
  assert(!await page.locator(".canvas-minimap").isVisible());
  await button("Minimap").click();
  await page.locator(".canvas-minimap").waitFor();
  if (await page.evaluate(() => document.fullscreenEnabled)) {
    await button("Full screen").click();
    await button("Exit full screen").click();
    await page.waitForFunction(() => !document.fullscreenElement);
  }
  await button("Collapse app").click();
  await card.waitFor({state:"hidden"});
  await button("Expand app").click();
  await card.waitFor();
  await page.locator(".canvas-find input").fill("no such project");
  await button("Show all sessions").click();
  await card.waitFor();
  await page.locator(".canvas-filters select").nth(2).selectOption("done");
  await card.waitFor({state:"hidden"});
  assert.equal(await page.locator(".session-card").count(), 1);
  await page.locator(".canvas-filters select").nth(2).selectOption("all");
  await button("Zoom in").click();
  await page.waitForFunction(() => parseInt(document.querySelector(".canvas-toolbar-secondary output").textContent) > 100);
  await button("Fit").click();
  await page.locator("[data-theme-switch]").click();
  assert.equal(await page.locator("html").getAttribute("data-theme"), "dark");

  for (const width of [390, 320]) {
    await page.setViewportSize({width, height: 850});
    await waitFrame();
    await card.waitFor();
    assert((await page.locator(".canvas-flow").boundingBox()).height > 480);
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), "Page overflows at " + width);
    await button("Filters").click();
    await page.locator(".canvas-session-list select").selectOption("codex:child");
    await button("Close inspector").click();
  }
  await tab("summary");
  assert(!await card.isVisible());
  assert.deepEqual(errors, []);
  console.log("Canvas CLI → Chromium checks passed (desktop, mobile, offline, privacy, interaction and persistence).");
} finally {
  await browser?.close();
  rmSync(home, { recursive: true, force: true });
}
