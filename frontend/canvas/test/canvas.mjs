import { checkIcon } from "./alignment.mjs";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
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
  await page.locator(".ws-home").waitFor();
  await page.keyboard.press("Control+k");
  const search = page.getByLabel("Global search");
  await search.fill("missing query");
  await page.getByText("No matches.", { exact: false }).first().waitFor();
  await page.keyboard.press("Escape");
  await search.waitFor({ state: "hidden" });
  await page.keyboard.press("Control+k");
  await search.fill("app parent");
  await page.keyboard.press("ArrowDown");
  assert(await page.locator(".ws-results .ws-row:focus").count());
  await page.keyboard.press("ArrowUp");
  assert(await search.evaluate(input => document.activeElement === input));
  await search.fill("codex:parent");
  await page.locator(".ws-results .ws-row").first().waitFor();
  await page.keyboard.press("Enter");
  page.once("dialog", dialog=>dialog.accept("Custom session name"));
  await button("Rename session").click();
  await page.locator(".inspector-head").getByText("Custom session name").waitFor();
  page.once("dialog", dialog=>dialog.accept(""));
  await button("Rename session").click();
  await checkIcon(page, "Close inspector");
  await button("Close inspector").click();
  await tab("projects");
  await page.locator(".ws-projects .ws-row").first().click();
  const projectSearch = page.getByLabel("Search project sessions");
  await projectSearch.fill("child gpt");
  assert.equal(await page.locator(".ws-history .ws-row").count(), 1);
  await projectSearch.fill("nonexistent");
  await button("Clear search").click();
  await page.getByLabel("Sort project sessions").selectOption("tokens");
  assert.equal(await page.locator(".ws-history .ws-row").count(), 2);
  await page.getByText("Monthly spending by session start", { exact:true }).click();
  await page.locator(".ws-project-detail details[open] p").first().waitFor();
  await button("Pin project").click();
  await page.reload();
  await button("Unpin").waitFor();
  await tab("summary");
  await button("Float monitor").click();
  const popup = page.waitForEvent("popup");
  await button("Detach monitor").click();
  const monitor = await popup;
  await monitor.getByText("Review in dashboard").waitFor();
  await monitor.close();
  await checkIcon(page, "Close monitor");
  await button("Close monitor").click();
  await button("Token Wrapped").click();
  await checkIcon(page, "Close wrapped");
  await button("Close wrapped").click();
  await button("Settings").click();
  await page.getByLabel("Overview layout").selectOption("numbers");
  assert.equal(await page.locator("body").getAttribute("data-layout"), "numbers");
  await page.getByLabel("Overview layout").selectOption("standard");
  await button("Close").click();
  await button("Share").click();
  await button("PNG card or README badge").click();
  await page.locator("#dismiss").click();
  await tab("projects");
  await button("History").click();
  await page.locator("#request-index summary").click();
  await page.locator("#request-index tbody").getByText("#2", {exact:true}).first().waitFor();
  await page.getByLabel("Filter dashboard rows").fill("#2");
  await page.locator("#request-index tbody").getByText("#1", {exact:true}).first().waitFor({state:"hidden"});
  assert.match(await page.locator("#request-index tbody").innerText(), /#2/);
  await page.getByLabel("Filter dashboard rows").fill("");
  assert.equal(await page.locator(".window.is-active template[data-charts]").count(),2);
  await tab("summary");
  await button("Analytics").click();
  await page.locator(".ws-activity").waitFor();
  await page.getByLabel("Request timeline date").fill("2000-01-01");
  await page.getByText("No requests recorded on this date.").waitFor();
  assert.equal(await page.locator(".window.is-active template[data-charts]").count(),0);
  await page.locator("[data-insights]").click();
  await page.getByLabel("Insight period").selectOption("yesterday");
  await page.getByText("No sessions started in this period.", {exact:false}).waitFor();
  await page.getByLabel("Insight period").selectOption("thisWeek");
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
  await page.locator(".share-preview img").waitFor();
  await checkIcon(page, "Close share dialog");
  const jpg = page.waitForEvent("download");
  await page.locator('[data-jpg="summary-card"]').click();
  assert.equal(readFileSync(await (await jpg).path()).readUInt16BE(),0xffd8);
  const pdf = await page.pdf();
  assert.equal(pdf.subarray(0,4).toString(),"%PDF");
  await tab("canvas");
  await card.waitFor();
  await page.locator(".catch-up > button").last().click();
  await checkIcon(page, "Close replay");
  await button("Play replay").click();
  await page.waitForFunction(() => Number(document.querySelector(".catch-replay input").value) > 0);
  await button("Open session ↗").click();
  await checkIcon(page, "Close inspector");
  await button("Close inspector").click();
  await button("List").click();
  await page.locator(".agent-rows details").first().waitFor();
  assert.equal(await page.locator(".react-flow").count(), 0);
  await page.getByLabel("Find a session").fill("no matches here");
  await button("Show all sessions").click();
  await button("Board").click();
  await page.locator(".ws-board").getByText("Turn ended", {exact:true}).waitFor();
  await page.locator(".ws-board .ws-row").first().click();
  await checkIcon(page, "Close inspector");
  await button("Close inspector").click();
  await button("Canvas").click();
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
  await tab("projects");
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
  await checkIcon(page, "Collapse app");
  await button("Collapse app").click();
  await card.waitFor({state:"hidden"});
  await button("Expand app").click();
  await card.waitFor();
  await page.locator(".canvas-find input").fill("no such project");
  await button("Show all sessions").click();
  await card.waitFor();
  assert(!await page.locator(".canvas-filters").isVisible());
  await button("Filters").click();
  await page.locator(".canvas-filters select").nth(2).selectOption("done");
  await card.waitFor({state:"hidden"});
  assert.equal(await page.locator(".session-card").count(), 1);
  await page.locator(".canvas-filters select").nth(2).selectOption("all");
  await button("Hide filters").click();
  await checkIcon(page, "Zoom in");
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
    await checkIcon(page, "Close inspector");
    await button("Close inspector").click();
  }
  await tab("summary");
  assert(!await card.isVisible());
  // A new turn in a long session must not count as an input request.
  const updateStatus = state => page.evaluate(state => {
    window.__codexStatsCanvasApi.updateSnapshot({
      mode: "snapshot", generated_at: new Date().toISOString(), sources: [],
      sessions: [{id:"codex:long", source:"codex", project_key:"demo", project_name:"Demo",
        title:"Long session", duration_seconds:7200, total_tokens:100, status:{state,evidence:{}}}]
    });
  }, state);
  for (const state of ["working","waiting","working"]) {
    await updateStatus(state);
    await page.getByText(state==="waiting" ? "1 awaiting input" : "1 working",{exact:true}).first().waitFor();
    assert.equal(await page.locator(".ws-alert").count(),state==="waiting"?1:0);
    assert(!/\b0 (working|awaiting input)/.test(await page.locator(".ws-counts").innerText()));
  }
  // Exercise the exact CLI rendering path without native gzip or base64 helpers.
  await page.addInitScript(() => {
    window.DecompressionStream = undefined;
    Uint8Array.fromBase64 = undefined;
  });
  await page.reload();
  await tab("summary");
  await page.locator(".ws-home").waitFor();
  await tab("projects");
  await page.locator(".ws-metrics").waitFor();
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await page.setViewportSize({width:1280, height:850});
  await tab("summary");
  await button("Share").click();
  await page.locator(".share-preview img").waitFor();
  const fallbackJpg = page.waitForEvent("download");
  await page.locator('[data-jpg="summary-card"]').click();
  assert.equal(readFileSync(await (await fallbackJpg).path()).readUInt16BE(), 0xffd8);
  // Run the actual demo generator. Splitting the xterm bundle on control
  // characters used to corrupt the generated script and leave Agents blank.
  const root = fileURLToPath(new URL("../../../", import.meta.url));
  const demo = join(home, "demo.html");
  writeFileSync(demo, execFileSync(process.env.PYTHON || "python3", ["scripts/build_demo.py"], {
    cwd: root, env: {...process.env, PYTHONPATH: join(root, "src")}, maxBuffer: 8 * 1024 * 1024,
  }));
  await page.goto(pathToFileURL(demo).href);
  await tab("canvas");
  await page.locator(".session-card").first().waitFor();
  assert.equal(await page.locator(".agent-dock").count(), 0);
  assert.equal(await button("Comms").count(), 0);
  await tab("projects");
  await page.locator(".ws-mix").waitFor();
  await page.getByLabel("Sort project sessions").selectOption("tokens");
  const amounts = await page.locator(".ws-history .ws-row").evaluateAll(rows =>
    rows.map(row => Number(row.querySelector("small").textContent.split(" tokens")[0].replace(/\D/g, ""))));
  assert(amounts.length > 1 && amounts[0] > amounts.at(-1));
  assert.deepEqual(amounts, [...amounts].sort((a,b) => b-a));
  await tab("summary");
  await page.locator('[data-window-button="week"]').click();
  await button("Chart daily sessions").click();
  assert.equal(await page.locator(".window.is-active .trend select").inputValue(), "sessions");
  assert.equal(await page.locator(".window.is-active [data-metric=sessions] rect").count(), 7);
  await tab("visual");
  await checkIcon(page, "Previous activity day");
  await checkIcon(page, "Next activity day");
  const activeDay = page.locator(".day-bars [aria-pressed=true]");
  await activeDay.press("Home");
  assert.equal(await page.locator(".day-bars button:first-child").getAttribute("aria-pressed"), "true");
  await activeDay.press("ArrowRight");
  assert.equal(await page.locator(".day-bars button:nth-child(2)").getAttribute("aria-pressed"), "true");
  await page.locator(".day-inspect").click();
  await checkIcon(page, "Close inspector");
  await button("Close inspector").click();
  await page.getByLabel("Jump to section").selectOption({label: "Work Rhythm"});
  await page.locator(".window.is-active .panel:focus").waitFor();
  await button("Back to report controls").click();
  await page.locator(".day-projects button").first().click();
  await page.locator(".ws-project-detail").waitFor();
  await page.setViewportSize({width:320, height:800});
  for (const view of ["projects","stats","summary","visual","canvas"]) {
    await tab(view);
    await waitFrame();
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), view + " overflows");
  }
  await page.waitForFunction(() => [...document.querySelectorAll(".session-card")].every(card => {
    const rect = card.getBoundingClientRect();
    return rect.left >= 0 && rect.right <= innerWidth;
  }));
  await page.evaluate(() => window.__codexStatsCanvasApi.updateSnapshot({
    mode:"snapshot", generated_at:new Date().toISOString(), sessions:[], sources:[]
  }));
  await page.getByText("Start your first session").waitFor();
  await button("Check data sources").click();
  await page.locator("#settings[open]").waitFor();
  await button("Close").click();
  await tab("summary");
  await page.getByText("Track your first session").waitFor();
  // A saved card may occupy another card's slot after a live update or resize.
  const restored = await browser.newPage({ viewport:{width:1465,height:800} });
  await restored.addInitScript(() => {
    localStorage.setItem("codex-stats-canvas-layout-v1", JSON.stringify({
      version:1, positions:{
        "session:codex:parent":{x:390,y:96},
        "session:codex:child":{x:400,y:86},
      },
    }));
  });
  await restored.goto(report);
  await restored.locator('[data-view-button="canvas"]').click();
  const noOverlap = async () => {
    const cards = restored.locator(".session-card");
    await cards.nth(2).waitFor();
    const rects = await cards.evaluateAll(items => items.map(el => el.getBoundingClientRect().toJSON()));
    for (const [i,a] of rects.entries()) for (const b of rects.slice(i+1)) {
      assert(a.right < b.left || b.right < a.left || a.bottom < b.top || b.bottom < a.top,
        "Restored session cards must stay separated");
    }
  };
  await noOverlap();
  await restored.locator('[data-id="session:codex:parent"] .session-inspect').click();
  await restored.locator(".canvas-inspector").waitFor();
  await noOverlap();
  const resize = restored.getByRole("separator", { name:"Resize inspector" });
  await resize.press("ArrowLeft");
  await restored.waitForFunction(() => document.querySelector(".canvas-inspector").clientWidth > 375);
  const graph = await restored.locator(".canvas-flow").boundingBox();
  assert(graph.x + graph.width <= (await restored.locator(".canvas-inspector").boundingBox()).x + 1);
  await restored.keyboard.press("Escape");
  await restored.getByRole("button",{name:"Reset view"}).click();

  const mixed = state => restored.evaluate(state => {
    const sessions = ["Parent","Guardian review","Code review","Test runner","Other"].map((title,i) => ({
      id:"codex:"+i, source:"codex", source_label:"Codex", agent_name:"Codex", title,
      project_name:"app", project_key:"app", total_tokens:100, requests:1,
      updated_at:new Date().toISOString(), context_limit:1000, context_used:400,
      parent_id:i && i<4 ? "codex:0" : null, is_subagent:i>0 && i<4,
      relationship_evidence:i===1 ? "guardian_review" : null,
      status:{state:["working",state,"done","waiting","working"][i], evidence:{}},
    }));
    window.__codexStatsCanvasApi.updateSnapshot({mode:"snapshot",generated_at:new Date().toISOString(),sessions,sources:[]});
  }, state);
  await mixed("done");
  const fold = restored.locator('[data-id="session:codex:0"] .fold-agents');
  await fold.waitFor();
  const countCards = n => restored.waitForFunction(n => document.querySelectorAll(".session-card").length === n,n);
  await countCards(3);
  assert.equal(await restored.locator(".session-card.status-waiting").count(),1);
  await fold.click();
  await countCards(5);
  const treeRoot = restored.locator('[data-id="session:codex:0"]');
  await treeRoot.hover();
  await restored.locator('[data-id="session:codex:4"].is-dimmed').waitFor();
  assert.equal(await restored.locator(".canvas-session.is-dimmed").count(),1);
  await restored.keyboard.press("f");
  await restored.locator(".mast").waitFor({state:"hidden"});
  assert(!await restored.locator(".canvas-toolbar").isVisible());
  await treeRoot.locator(".focus-branch").click();
  await countCards(4);
  await restored.keyboard.press("Escape");
  await countCards(5);
  await restored.keyboard.press("Escape");
  await restored.locator(".mast").waitFor();
  await fold.click();
  await countCards(3);
  await mixed("waiting");
  await countCards(4);
  assert.equal(await restored.locator(".session-card.status-waiting").count(),2);
  await restored.getByRole("button",{name:"Fit project app"}).click();
  await restored.getByRole("button",{name:"List",exact:true}).click();
  await restored.getByLabel("Time",{exact:true}).selectOption("week");
  await restored.evaluate(() => {
    const now = new Date().toISOString();
    const sessions = Array.from({length:501}, (_,i) => ({
      id:"codex:"+i, source:"codex", source_label:"Codex", agent_name:"Codex", title:"Review "+i,
      project_name:i ? "other" : "app", project_key:i ? "other" : "app",
      total_tokens:100, requests:1, updated_at:now, status:{state:"working", evidence:{}},
    }));
    sessions.push({...sessions[0], id:"opencode:1", source:"opencode", source_label:"OpenCode",
      agent_name:"OpenCode", title:"Implement", model:"test-model", status:{state:"done", evidence:{}}});
    window.__codexStatsCanvasApi.updateSnapshot({mode:"snapshot",generated_at:now,sessions,sources:[]});
  });
  const mixedProject = restored.locator(".agent-rows section").filter({hasText:"Review 0"});
  await mixedProject.getByText(/OpenCode · test-model/).waitFor();
  assert.equal(await mixedProject.locator(".ws-row").count(),2);
  await restored.close();
  assert.deepEqual(errors, []);
  console.log("Canvas CLI → Chromium checks passed (desktop, mobile, offline, privacy, interaction and persistence).");
} finally {
  await browser?.close();
  rmSync(home, { recursive: true, force: true });
}
