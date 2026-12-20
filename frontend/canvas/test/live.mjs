import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { appendFileSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const home = mkdtempSync(join(tmpdir(), "canvas-live-"));
const python = process.env.PYTHON || "python3";
let browser;
try {
  const fixture = fileURLToPath(new URL("./report.py", import.meta.url));
  const report = execFileSync(python, [fixture], { cwd: home, encoding: "utf8" }).trim().split("\n").at(-1);
  assert.match(report, /^http:\/\/127\.0\.0\.1:/);
  const origin = new URL(report).origin;
  const snapshot = join(home, ".cache/codex-stats/dashboard.html");
  const saved = readFileSync(snapshot, "utf8");
  assert(!saved.includes(new URL(report).hash));
  assert(!saved.includes("PRIVATE-SYNTHETIC"));

  browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1400, height: 930 } });
  page.setDefaultTimeout(6000);
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  page.on("request", req => { if (new URL(req.url()).origin !== origin) errors.push(req.url()); });
  await page.goto(report, { waitUntil: "domcontentloaded" });
  await page.waitForURL("**/dashboard-*/", {waitUntil:"domcontentloaded"});
  assert(!page.url().includes("#"));
  assert.equal(await page.locator("body").getAttribute("data-view"), "summary");
  await page.locator('[data-view-button="canvas"]').click();
  await page.locator(".mode-live").waitFor();
  await page.getByText("Watching for local activity").waitFor();
  const parent = page.locator(".session-card").filter({ hasText: "Codex session parent" });
  await parent.locator(".status-working").waitFor();
  await parent.click();
  await page.getByRole("tab", {name:"Conversation"}).click();
  await page.getByText("PRIVATE-SYNTHETIC-PROMPT").waitFor();
  assert(!await page.getByText("PRIVATE-SYNTHETIC-ARGUMENT").count());
  const path = join(home, ".codex/parent.jsonl");
  const line = (payload, type = "event_msg") => JSON.stringify({ timestamp: new Date().toISOString(), type, payload }) + "\n";
  const latencies = [];
  async function measure(label, write, verify) {
    const start = performance.now();
    write();
    await verify();
    await page.evaluate(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))));
    const ms = Math.round(performance.now() - start);
    latencies.push([label, ms]);
    assert(ms < 2000, label + " update took " + ms + "ms");
  }
  const usage = line({ type: "token_count", info: {total_token_usage: { total_tokens: 16400 }} });
  appendFileSync(path, usage.slice(0, -4));
  await page.waitForTimeout(550);
  assert.match(await parent.innerText(), /4.2k tokens/);
  await measure("partial append", () => appendFileSync(path, usage.slice(-4)), () => parent.getByText("16.4k tokens").waitFor());
  assert.match(await page.locator(".canvas-latest").innerText(), /Codex session parent/);
  await measure("conversation", () => appendFileSync(path, line({type:"agent_message", message:"Visible reply"})),
    () => page.getByText("Visible reply").waitFor());
  await page.keyboard.press("Escape");
  await page.evaluate(() => {
    window.alerts = [];
    window.Notification = class {
      static requestPermission() { return Promise.resolve("granted"); }
      constructor(title, options) { window.alerts.push([title,options.body]); }
    };
  });
  await page.getByRole("button",{name:"Enable alerts"}).click();
  await page.getByRole("button",{name:"Alerts on"}).waitFor();
  const repeated = Array.from({length:10}, (_, i) => line({
    type:"function_call", name:"exec_command", arguments:'{"cmd":"PRIVATE-REPEATED"}', call_id:"repeat"+i,
  }, "response_item")).join("");
  await measure("repeating", () => appendFileSync(path, repeated),
    () => parent.locator(".status-repeating").waitFor());
  await parent.click();
  await page.getByText(/same tool ran 10 times/).waitFor();
  assert(!await page.getByText("PRIVATE-REPEATED").count());
  await page.keyboard.press("Escape");
  await measure("question", () => appendFileSync(path, line({type:"function_call", name:"request_user_input", call_id:"q"}, "response_item")),
    () => parent.locator(".status-waiting").waitFor());
  await page.getByRole("button", {name:"1 needs you"}).waitFor();
  assert.deepEqual(await page.evaluate(()=>window.alerts),[["An agent needs input","Open Canvas to review the request."]]);
  await page.getByLabel("Recent activity").waitFor();
  await measure("answer", () => appendFileSync(path, line({type:"function_call_output", call_id:"q", output:"ok"}, "response_item")),
    () => parent.locator(".status-working").waitFor());
  await measure("completion", () => appendFileSync(path, line({ type:"task_complete", turn_id:"parent" })),
    () => parent.locator(".status-done").waitFor());
  await parent.click();
  await page.getByRole("tab",{name:"Tools"}).click();
  const slider = page.getByLabel("Replay tool call");
  await slider.focus();
  await page.keyboard.press("End");
  assert.equal(await slider.inputValue(),await slider.getAttribute("max"));
  await page.keyboard.press("Escape");
  const newLog = join(home, ".codex/new.jsonl");
  writeFileSync(newLog, line({source:{subagent:{thread_spawn:{parent_thread_id:"parent"}}}}, "session_meta")
    + line({type:"task_started", turn_id:"new"}));
  await measure("new child", () => execFileSync(python, ["-c", `
import sqlite3
with sqlite3.connect(".codex/state_5.sqlite") as db:
    db.execute("INSERT INTO threads SELECT 'new', created_at, updated_at, cwd, model, model_provider, 72, replace(rollout_path, 'parent.jsonl', 'new.jsonl'), git_branch, git_origin_url FROM threads WHERE id='parent'")
`], {cwd:home}), () => page.locator(".session-card").filter({hasText:"Codex subagent new"}).waitFor());
  await page.locator(".react-flow__edge-path").nth(1).waitFor({state:"attached"});

  const dir = join(home, ".claude/projects/app");
  mkdirSync(dir, {recursive:true});
  await measure("new Claude session", () => writeFileSync(join(dir, "sample.jsonl"), line({
    content:[{type:"text", text:"Hello"}], stop_reason:"end_turn", model:"claude"
  }, "assistant").replace('"payload":', '"message":')), () => page.locator('.canvas-session-list option').filter({hasText:"Claude Code session sample"}).waitFor({state:"attached"}));
  assert.equal(await page.evaluate(() => performance.getEntriesByType("navigation").length), 1);
  assert.equal(readFileSync(snapshot, "utf8"), saved);
  await page.locator('[data-view-button="summary"]').click();
  await Promise.all([page.waitForEvent("domcontentloaded"),page.locator("#refresh-report").click()]);
  await page.getByRole("button", {name:"Analytics",exact:true}).click();
  await page.locator("[data-insights]").click();
  await page.locator("#findings table").waitFor();
  const directHome = join(home, "direct");
  mkdirSync(directHome);
  const direct = execFileSync(python, [fixture, "--live"], { cwd: directHome, encoding: "utf8" }).trim().split("\n").at(-1);
  const canvas = await browser.newPage();
  canvas.on("pageerror", error => errors.push(error.message));
  await canvas.goto(direct, {waitUntil: "domcontentloaded"});
  await canvas.locator(".mode-live").waitFor({ timeout: 6000 });
  assert.equal(await canvas.locator("body").getAttribute("data-view"), "canvas");
  assert.deepEqual(errors, []);
  console.log("Measured live updates (ms)", latencies);
} finally {
  await browser?.close();
  rmSync(home, { recursive: true, force: true });
}
