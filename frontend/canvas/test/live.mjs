import { checkIcon } from "./alignment.mjs";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { appendFileSync, mkdirSync, mkdtempSync, realpathSync, readFileSync, rmSync, writeFileSync } from "node:fs";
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
  assert.equal(await page.locator("body").getAttribute("data-view"), "canvas");
  await page.locator(".task-board").waitFor();
  const rowActions = page.getByRole("button",{name:/More actions for Codex session parent/});
  await rowActions.click();
  await page.locator(".board-conversation footer").getByText("Inspect",{exact:false}).waitFor();
  await rowActions.click();
  await page.locator(".task-title").filter({hasText:"Codex session parent"}).click();
  const checkout = join(home, "app");
  mkdirSync(checkout, {recursive:true});
  const runGit = (...args) => execFileSync("git", args, {cwd:checkout});
  runGit("init", "-q");
  writeFileSync(join(checkout,"sample.txt"), "before edit\n");
  runGit("add","sample.txt");
  runGit("-c","user.name=Test","-c","user.email=test@example.org","commit","-qm","baseline");
  writeFileSync(join(checkout,"sample.txt"), "after edit\n");
  await page.locator(".workspace-side").getByText("Changes",{exact:true}).click();
  await page.locator(".session-changes .added").filter({hasText:"+after edit"}).waitFor();
  await page.locator(".session-changes .removed").filter({hasText:"-before edit"}).waitFor();
  await page.locator(".workspace-side").getByText("Activity",{exact:true}).click();
  await page.getByText("Prepare handoff",{exact:true}).click();
  assert.match(await page.getByLabel("Handoff brief").inputValue(),/Continue this task/);
  await page.locator(".desk-context").getByText("Cancel").click();
  await page.getByText("← Home").click();
  await page.locator(".agent-modes").getByText("Canvas").click();
  await page.locator(".mode-live").waitFor();
  await page.getByText("Watching for local activity").waitFor();
  await page.locator("#find-anything").click();
  await page.getByLabel("Global search").fill("PRIVATE-SYNTHETIC-PROMPT");
  await page.getByLabel(/Search inside conversations/).check();
  await page.locator(".history-hit").first().waitFor();
  assert.match(await page.locator(".history-hit").first().innerText(),/PRIVATE-SYNTHETIC-PROMPT/);
  await page.locator(".history-hit").first().click();
  await page.locator(".ws-drawer [data-match=true]").getByText("PRIVATE-SYNTHETIC-PROMPT").waitFor();
  await page.locator(".ws-drawer").getByLabel("Close inspector").click();
  await page.locator("#find-anything").click();
  await page.getByText("Local search settings").click();
  await page.getByText("Clear index",{exact:true}).click();
  await page.locator(".history-hit").first().waitFor({state:"detached"});
  await page.locator(".ws-search[open]").getByText("Close",{exact:true}).click();
  const follow = page.getByRole("button", {name:"Follow",exact:true});
  await follow.click();
  assert.equal(await follow.getAttribute("aria-pressed"),"true");
  await follow.click();
  const parent = page.locator(".session-card").filter({ hasText: "Codex session parent" });
  await parent.locator(".status-working").waitFor();
  const running = page.getByLabel("Running agents", {exact:true});
  await running.waitFor();
  assert.match(await running.textContent(), /Codex session parent/);
  await parent.click({button:"right"});
  await page.getByLabel("Room name").fill("API team");
  await page.getByRole("button",{name:"Create Comms"}).click();
  await page.locator(".comms-frame").getByText("API team").waitFor();
  await page.locator(".comms-member").getByText(/Observe only/).waitFor();
  await page.getByText(/No agent can read messages yet/).waitFor();
  await page.keyboard.press("Escape");
  await page.locator(".comms-panel").waitFor({state:"detached"});
  const other = page.locator('[data-id="session:codex:other"] .session-card');
  const drag = async target => {
    const box = await other.boundingBox();
    await page.mouse.move(box.x + 50, box.y + 65);
    await page.mouse.down();
    await page.mouse.move(target.x + 60, target.y + 40, {steps:15});
    await page.mouse.up();
  };
  await drag(await page.locator(".comms-frame").boundingBox());
  await page.locator(".comms-frame").getByText(/2 members/).waitFor();
  await drag(await page.locator(".project-group:not(.comms-frame)").first().boundingBox());
  await page.locator(".comms-frame").getByText(/1 member/).waitFor();
  await page.locator(".comms-frame").getByText("+ Add agent").click();
  await page.locator(".agent-launch").waitFor();
  await page.locator(".agent-launch select option:checked").filter({hasText:"API team"}).waitFor({state:"attached"});
  await checkIcon(page, "Cancel");
  await page.locator(".agent-launch").getByLabel("Cancel").click();
  const actions = page.locator(".comms-frame .room-actions");
  const menu = page.locator(".room-menu");
  await actions.click();
  page.once("dialog", d=>d.accept("API review"));
  await menu.getByText("Rename room").click();
  await page.locator(".comms-frame").getByText("API review").waitFor();
  await page.locator(".comms-frame").getByText(/member/).click();
  await page.getByPlaceholder("Write a message").fill("Review endpoint");
  await page.getByRole("button",{name:"Send",exact:true}).click();
  await page.locator(".comms-log").getByText("Review endpoint").waitFor();
  await page.getByText("Not retrieved yet").waitFor();
  await page.getByRole("button",{name:"Pause sharing"}).click();
  await page.getByPlaceholder("Sharing paused").waitFor();
  await page.locator(".comms-panel .room-actions").click();
  await menu.getByText("Resume sharing").click();
  await page.getByPlaceholder("Write a message").waitFor();
  await checkIcon(page, "Close Comms");
  await page.getByLabel("Close Comms").click();
  await actions.click();
  page.once("dialog", d=>d.accept());
  await menu.getByText("Remove all members").click();
  await page.locator(".comms-frame").getByText(/0 members/).waitFor();
  await page.locator(".comms-frame").getByText(/0 members/).click();
  await page.locator(".comms-log").getByText("Review endpoint").waitFor();
  await page.locator(".comms-panel .room-actions").click();
  page.once("dialog", d=>d.accept());
  await menu.getByText("Delete room").click();
  await page.locator(".comms-frame").waitFor({state:"detached"});
  await page.getByLabel("Close Comms").click();
  let delivered;
  await page.route("**/codex-control", async route => {
    const body = route.request().postDataJSON();
    if (body.action === "steer") delivered = body;
    await route.fulfill({json:body.action === "steer" ? {state:"accepted"} : {state:"active",turn:"sample"}});
  });
  await parent.click();
  await page.getByLabel("Steer Codex").fill("Run tests");
  await page.getByRole("button",{name:"Send instruction"}).click();
  await page.getByText("Instruction accepted by Codex.").waitFor();
  assert.equal(delivered.turn,"sample");
  assert.equal(delivered.text,"Run tests");
  await page.getByRole("tab", {name:"Conversation"}).click();
  await page.getByText("PRIVATE-SYNTHETIC-PROMPT").waitFor();
  await page.locator(".agent-markdown strong").filter({hasText:"Updated"}).first().waitFor();
  assert.equal(await page.locator(".agent-markdown em").first().innerText(), "example");
  await page.locator(".inspector-tabs").getByText("Changes").click();
  await page.locator(".canvas-inspector .session-changes").waitFor();
  await page.getByText("Hide changes").click();
  assert(!await page.getByText("PRIVATE-SYNTHETIC-ARGUMENT").count());
  await page.getByText("Export session", {exact: true}).click();
  await page.getByRole("button", {name: "Save session folder"}).click();
  const savedFolder = await page.getByText(/^Saved to /).innerText();
  const folder = savedFolder.slice("Saved to ".length);
  assert.equal(realpathSync(join(folder, "..")), realpathSync(join(home, "Downloads", "Agenting Desk")));
  assert(readFileSync(join(folder, "conversation.txt"), "utf8").includes("PRIVATE-SYNTHETIC-PROMPT"));
  const exported = JSON.parse(readFileSync(join(folder, "session.json"), "utf8"));
  assert.equal(exported.id, "codex:parent");
  const tools = readFileSync(join(folder, "tools.jsonl"), "utf8");
  assert.equal(tools.split("\n").filter(Boolean).length, exported.tool_count);
  assert(!tools.includes("PRIVATE-SYNTHETIC-ARGUMENT"));
  await page.getByText("Export session", {exact: true}).click();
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
  await page.getByText("Inspect session →").click();
  await page.getByText(/same tool ran 10 times/).waitFor();
  assert(!await page.getByText("PRIVATE-REPEATED").count());
  await page.keyboard.press("Escape");
  await measure("question", () => appendFileSync(path, line({type:"function_call", name:"request_user_input", call_id:"q"}, "response_item")),
    () => parent.locator(".status-waiting").waitFor());
  await page.getByRole("button", {name:"1 needs you"}).waitFor();
  assert.deepEqual(await page.evaluate(()=>window.alerts),[["An agent needs input","Open Canvas to review the request."]]);
  await page.getByLabel("Recent activity").waitFor();
  await page.getByRole("button",{name:"Inbox · 1 unread"}).click();
  await page.locator(".desk-inbox").getByText("Mark read").click();
  await page.locator(".desk-inbox").getByText("Mark unread").waitFor();
  await page.locator(".desk-inbox").getByText("Close",{exact:true}).click();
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
  await page.locator(".agent-modes").getByText("Board").click();
  const workingLane = page.locator(".task-columns section").nth(1);
  const thread = workingLane.locator(".board-conversation").filter({hasText:"Codex session parent"});
  const recentThread = page.locator(".task-columns section").nth(4).locator(".board-conversation").filter({hasText:"Codex session parent"});
  await thread.locator(".conversation-state").filter({hasText:"Ready for follow-up"}).waitFor();
  assert.equal(await thread.getAttribute("data-active"), "false");
  await thread.getByText("1 subagent").waitFor();
  await thread.getByText("Mark done").click();
  await thread.waitFor({state:"detached"});
  await page.getByText("Done · 1").waitFor();
  await measure("follow-up", () => appendFileSync(path, line({type:"task_started",turn_id:"second"}) +
    line({type:"user_message",message:"Please keep going",turn_id:"second"})),
    () => thread.locator(".conversation-state").filter({hasText:"Working"}).waitFor());
  assert.equal(await thread.count(),1);
  appendFileSync(path, line({type:"task_complete",turn_id:"second"}));
  await thread.locator(".conversation-state").filter({hasText:"Ready for follow-up"}).waitFor();
  assert.equal(await recentThread.count(),0);
  const timeout = page.getByLabel("Follow-up window");
  await timeout.selectOption("0");
  await recentThread.locator(".conversation-state").filter({hasText:"Turn complete"}).waitFor();
  assert.equal(await thread.count(),0);
  await page.getByText("Done · 0").waitFor();
  await timeout.selectOption("10");
  await thread.locator(".conversation-state").filter({hasText:"Ready for follow-up"}).waitFor();
  await page.locator(".agent-modes").getByText("Canvas").click();
  const newLog = join(home, ".codex/new.jsonl");
  writeFileSync(newLog, line({source:{subagent:{thread_spawn:{parent_thread_id:"parent"}}}}, "session_meta")
    + line({type:"task_started", turn_id:"new"}));
  await measure("new child", () => execFileSync(python, ["-c", `
import sqlite3
with sqlite3.connect(".codex/state_5.sqlite") as db:
    db.execute("INSERT INTO threads SELECT 'new', created_at, updated_at, cwd, model, model_provider, 72, replace(rollout_path, 'parent.jsonl', 'new.jsonl'), git_branch, git_origin_url FROM threads WHERE id='parent'")
`], {cwd:home}), () => page.locator(".session-card").filter({hasText:"Codex subagent new"}).waitFor());
  await page.locator(".react-flow__edge-path").nth(1).waitFor({state:"attached"});

  writeFileSync(join(home, ".codex/review.jsonl"),
    line({source:{subagent:{other:"guardian"}}, parent_thread_id:"parent"}, "session_meta"));
  execFileSync(python, ["-c", `
import sqlite3
with sqlite3.connect(".codex/state_5.sqlite") as db:
    db.execute("INSERT INTO threads SELECT 'review', created_at, updated_at, cwd, model, model_provider, 72, replace(rollout_path, 'parent.jsonl', 'review.jsonl'), git_branch, git_origin_url FROM threads WHERE id='parent'")
`], {cwd:home});
  const reviewEdge = page.locator('[data-id="edge:codex:parent:codex:review"] .react-flow__edge-path');
  await reviewEdge.waitFor({state:"attached"});
  assert(await reviewEdge.evaluate(path => path.getTotalLength() > 0 && getComputedStyle(path).strokeDasharray !== "none"));
  assert.equal(await page.locator(".react-flow__edge-path").count(), 3);

  const dir = join(home, ".claude/projects/app");
  mkdirSync(dir, {recursive:true});
  await measure("new Claude session", () => writeFileSync(join(dir, "sample.jsonl"), line({
    content:[{type:"text", text:"Hello"}], stop_reason:"end_turn", model:"claude"
  }, "assistant").replace('"payload":', '"message":')), () => page.locator('.canvas-session-list option').filter({hasText:"Claude Code session sample"}).waitFor({state:"attached"}));
  assert.equal(await page.evaluate(() => performance.getEntriesByType("navigation").length), 1);
  assert.equal(readFileSync(snapshot, "utf8"), saved);
  await page.locator('[data-view-button="summary"]').click();
  await page.evaluate(() => localStorage.setItem("stats.agentsSeen", String(Date.now()-60000)));
  await page.locator('[data-view-button="canvas"]').click();
  await page.getByText(/While you were away/).waitFor();
  await page.locator('[data-view-button="summary"]').click();
  await Promise.all([page.waitForEvent("domcontentloaded"),page.locator("#refresh-report").click()]);
  await page.getByRole("button", {name:"Analytics",exact:true}).click();
  await page.locator("[data-insights]").click();
  await page.locator("#findings table").waitFor();
  const directHome = join(home, "direct");
  mkdirSync(directHome);
  const git = (...args) => execFileSync("git",args,{cwd:directHome});
  git("init","-q");
  writeFileSync(join(directHome,"sample.txt"),"before\n");
  git("add","sample.txt");
  git("-c","user.name=Fixture","-c","user.email=fixture@example.invalid","-c","commit.gpgSign=false","commit","-qm","Fixture");
  writeFileSync(join(directHome,"sample.txt"),"after\n");
  const bin = join(directHome, ".local/bin");
  mkdirSync(bin, {recursive:true});
  writeFileSync(join(bin, "codex"), `#!/bin/sh
if [ "$1" = login ]; then exit 0; fi
case "$*" in
  *"Quick fixture"*)
    echo "Task completed"
    read answer
    echo "$answer" > quick-answer
    echo "Permission requested [y/n]"
    read finish
    exit 0;;
esac
test -t 0 && test -t 1 && test "$2" = sample-model || exit 1
if [ "$3" = "--" ] && [ "$4" != "Check the build" ]; then exit 3; fi
/bin/stty size < /dev/tty || exit 2
echo "Permission requested [y/n]"
read answer
printf '\\033[2J\\033[H'
if [ "$answer" = y ]; then echo "Task completed"; fi
read finish
`, {mode:0o755});
  const direct = execFileSync(python, [fixture], { cwd: directHome, encoding: "utf8" }).trim().split("\n").at(-1);
  const context = await browser.newContext();
  let canvas = await context.newPage();
  canvas.on("pageerror", error => errors.push(error.message));
  await canvas.goto(direct, {waitUntil: "domcontentloaded"});
  await canvas.locator(".task-board").waitFor({ timeout: 6000 });
  assert.equal(await canvas.locator("body").getAttribute("data-view"), "canvas");
  canvas.setDefaultTimeout(8000);
  await canvas.locator('.agent-modes [aria-pressed=true]').filter({hasText:"Home"}).waitFor();
  await canvas.setViewportSize({width:390,height:844});
  assert(await canvas.locator(".task-board").evaluate(el=>el.scrollWidth<=el.clientWidth));
  await canvas.locator(".desk-project").click();
  const mobilePicker = canvas.getByRole("dialog",{name:"Choose project"});
  assert(await mobilePicker.evaluate(el=>el.scrollWidth<=el.clientWidth));
  await mobilePicker.getByLabel("Quick project directory").fill("no-such-project-1234");
  await mobilePicker.getByText(/No matches/).waitFor();
  await mobilePicker.getByText("Cancel").click();
  await canvas.setViewportSize({width:1280,height:800});
  await canvas.getByLabel("Quick task",{exact:true}).focus();
  await canvas.getByText("Explain this project",{exact:true}).click();
  assert.match(await canvas.getByLabel("Quick task",{exact:true}).inputValue(), /Explain how/);
  await canvas.locator(".agent-modes").getByText("List").click();
  await canvas.locator(".agent-modes").getByText("Home").click();
  assert.match(await canvas.getByLabel("Quick task",{exact:true}).inputValue(), /Explain how/);
  await canvas.locator('[data-view-button="projects"]').click();
  await canvas.locator('[data-view-button="canvas"]').click();
  assert.match(await canvas.getByLabel("Quick task",{exact:true}).inputValue(), /Explain how/);
  await canvas.keyboard.press("/");
  assert(await canvas.getByLabel("Quick task",{exact:true}).evaluate(el=>el===document.activeElement));
  await canvas.getByRole("button",{name:"Options +",exact:true}).click();
  await canvas.getByLabel("Quick team").waitFor();
  canvas.once("dialog",d=>d.accept("Explain code"));
  await canvas.getByText("Save as template").click();
  await canvas.getByLabel("Quick task",{exact:true}).fill("");
  await canvas.getByText("Explain code",{exact:true}).click();
  assert.match(await canvas.getByLabel("Quick task",{exact:true}).inputValue(), /Explain how/);
  await canvas.getByLabel("Remove Explain code").click();
  await canvas.getByLabel("Quick agent").selectOption("codex");
  const picker = canvas.getByRole("dialog",{name:"Choose project"});
  await canvas.locator(".desk-project").click();
  await picker.getByText("Browse folders").click();
  await picker.getByText("Use this folder").click();
  await canvas.locator(".desk-project").click();
  await picker.getByLabel("Quick project directory").fill(directHome);
  await picker.getByLabel("Quick project directory").press("Enter");
  await picker.waitFor({state:"hidden"});
  assert.equal(await canvas.locator(".desk-project").getAttribute("title"),directHome);
  await canvas.getByLabel("Quick task",{exact:true}).fill("Quick fixture");
  await canvas.getByLabel("Quick task",{exact:true}).press("Enter");
  await canvas.locator(".task-workspace").getByText("Quick fixture",{exact:true}).first().waitFor();
  await canvas.getByText("← Home").click();
  const fixtureCard = canvas.locator(".task-columns article").filter({hasText:"Quick fixture"});
  await fixtureCard.getByText("Reply ↗").waitFor();
  const filters = canvas.getByLabel("Filter by status");
  await filters.selectOption({label:"Working"});
  assert.equal(await fixtureCard.count(),0);
  await filters.selectOption("");
  await fixtureCard.getByText("Reply ↗").click();
  await canvas.getByLabel("Follow-up",{exact:true}).fill("Check again");
  await canvas.getByText("Send ↵",{exact:true}).click();
  await canvas.getByRole("button",{name:/Continue Quick fixture/}).click();
  await canvas.getByText("Open terminal to respond ↗").waitFor();
  assert.equal(readFileSync(join(directHome,"quick-answer"),"utf8").trim(),"Check again");
  await canvas.locator(".task-workspace").getByText("Terminal ↗",{exact:true}).click();
  await canvas.locator(".agent-window:visible").waitFor();
  const firstTerm = await canvas.getByLabel("Find terminal").locator("option").last().getAttribute("value");
  await canvas.close();
  const again = execFileSync(python,["-c",`
from unittest.mock import patch
import os,sys
from pathlib import Path
sys.path.insert(0,str(Path(sys.argv[1]).resolve().parents[3]/"src"))
from codex_stats.cli import main
with patch.dict(os.environ, {"HOME":os.getcwd(),"CODEX_STATS_DISABLE_LEADERBOARD":"1"},clear=True),patch("webbrowser.open",return_value=True) as browser:
    assert main(["--browser"])==0
    print(browser.call_args.args[0])
`,fixture],{cwd:directHome,encoding:"utf8"}).trim().split("\n").at(-1);
  assert.equal(new URL(again).origin,new URL(direct).origin);
  assert.notEqual(again,direct);
  canvas=await context.newPage();
  canvas.setDefaultTimeout(8000);
  canvas.on("pageerror", error=>errors.push(error.message));
  await canvas.goto(again,{waitUntil:"domcontentloaded"});
  await canvas.locator(".agent-window:visible").waitFor();
  assert.equal(await canvas.getByLabel("Find terminal").locator("option").last().getAttribute("value"),firstTerm);
  await canvas.locator(".task-workspace").waitFor();
  canvas.once("dialog",d=>d.accept());
  await checkIcon(canvas, "Minimize to card");
  await canvas.getByText("End session",{exact:true}).click();
  await canvas.locator(".agent-window:visible").waitFor({state:"detached"});
  await canvas.getByText("← Home").click();
  await canvas.locator(".agent-modes").getByText("Board").click();
  await canvas.getByText("＋ New task").click();
  await checkIcon(canvas, "Close task");
  await canvas.getByLabel("Task instructions").fill("Check the build");
  await canvas.getByText("Add to backlog").click();
  await canvas.locator(".task-title").getByText("Check the build").waitFor();
  await canvas.reload();
  await canvas.getByText("Start ↗").click();
  await canvas.locator(".agent-launch").getByText("Browse folders").click();
  await canvas.locator(".agent-launch").getByText("Use this folder").click();
  await canvas.getByLabel("Model ID").fill("sample-model");
  await canvas.getByText("Save preset locally").click();
  await canvas.getByText("Launch agent ↗").click();
  await canvas.locator(".agent-screen .xterm").waitFor();
  await canvas.getByTitle("Minimize to card").click();
  await canvas.locator(".task-columns section").filter({hasText:"Needs me"}).getByText("Check the build").waitFor();
  await canvas.locator(".task-title").getByText("Check the build").click();
  await canvas.locator(".workspace-content .added").filter({hasText:"+after"}).waitFor();
  await canvas.locator("button.review-line").filter({hasText:"+after"}).click();
  assert.match(await canvas.getByLabel("Review comments").inputValue(), /sample.txt:1/);
  await canvas.getByText("Task details",{exact:true}).click();
  await canvas.locator("dialog .added").filter({hasText:"+after"}).waitFor();
  await canvas.getByText("Mark done").click();
  await canvas.getByText("Done · 1").click();
  await canvas.locator(".task-title").getByText("Check the build").click();
  await canvas.getByText("Task details",{exact:true}).click();
  await canvas.getByText("Reopen",{exact:true}).click();
  await canvas.getByText("Back to board").click();
  await canvas.locator(".agent-modes").getByText("Canvas").click();
  await canvas.locator(".session-card.status-waiting .terminal-open").waitFor();
  const play = canvas.getByRole("button", {name:"Open running terminal for direct"});
  await canvas.locator(".session-card").filter({has:play}).locator(".session-inspect").click();
  await canvas.getByText("Open live terminal").waitFor();
  await canvas.getByLabel("Close inspector").click();
  const recorded = canvas.locator('[data-id="session:codex:managed"] .session-card');
  writeFileSync(join(directHome, ".codex/managed.jsonl"),
    line({source:"cli",id:"managed"},"session_meta") + line({type:"task_started",turn_id:"managed"}));
  execFileSync(python, ["-c", `
import sqlite3, time, os
with sqlite3.connect(".codex/state_5.sqlite") as db:
    db.execute("INSERT INTO threads VALUES ('managed', ?, ?, ?, 'sample-model', 'openai', 4200, ?, 'main', NULL)",
        (int(time.time()), int(time.time()), os.getcwd(), os.path.abspath('.codex/managed.jsonl')))
`], {cwd:directHome});
  await recorded.locator(".terminal-open").waitFor();
  assert.equal(await canvas.locator(".agent-card").count(), 0);
  assert.equal(await play.count(), 1);
  await recorded.getByText(/4.2k tokens/).waitFor();
  await recorded.locator(".session-inspect").click();
  await canvas.getByRole("tab",{name:"Usage"}).waitFor();
  await canvas.getByLabel("Close inspector").click();
  await play.click();
  await canvas.getByTitle("Minimize to card").click();
  await canvas.reload();
  await canvas.locator(".session-card.status-waiting .terminal-open").waitFor();
  await canvas.locator(".session-card").filter({has:play}).click();
  await canvas.keyboard.press("y");
  await canvas.keyboard.press("Enter");
  await recorded.locator(".status-working").waitFor();
  await canvas.getByText("＋ New agent").click();
  await canvas.locator(".agent-launch button").filter({hasText:"sample-model"}).click();
  assert.equal(await canvas.getByLabel("Model ID").inputValue(),"sample-model");
  const conflict = canvas.waitForEvent("dialog");
  const launching = canvas.getByText("Launch agent ↗").click();
  const warning = await conflict;
  assert.match(warning.message(), /Changes could overlap/);
  await warning.dismiss();
  await launching;
  assert.equal(await canvas.locator(".agent-window:visible").count(),1);
  canvas.once("dialog",d=>d.accept());
  await canvas.getByText("Launch agent ↗").click();
  await canvas.locator(".session-card.status-waiting .terminal-open").waitFor();
  await canvas.getByText("Tile",{exact:true}).click();
  assert.equal(await canvas.locator(".agent-window:visible").count(), 2);
  canvas.on("dialog", dialog=>dialog.accept());
  await canvas.getByText("End session",{exact:true}).last().click();
  await canvas.locator(".terminal-open").nth(1).waitFor({state:"detached"});
  await canvas.getByText("End session",{exact:true}).click();

  await play.waitFor({state:"detached"});
  await recorded.click();
  await canvas.getByRole("tab",{name:"Usage"}).waitFor();
  assert.equal(await canvas.locator(".agent-window:visible").count(), 0);
  await canvas.getByLabel("Close inspector").click();
  await canvas.getByText("＋ New agent").click();
  await canvas.locator(".agent-launch button").filter({hasText:"sample-model"}).click();
  await canvas.getByLabel("Agents to launch").selectOption("2");
  await canvas.getByLabel("Shared brief").fill("Split the fixture review");
  await canvas.getByText("Launch 2 agents ↗").click();
  await canvas.locator(".agent-window:visible").nth(1).waitFor();
  await canvas.locator(".comms-frame").getByText(/2 members/).waitFor();
  await canvas.getByTitle("Minimize to card").last().click();
  await canvas.locator(".agent-window:visible").getByTitle("Minimize to card").click();
  await canvas.locator(".comms-frame").getByText(/2 members/).click();
  await canvas.locator(".comms-log").getByText("Split the fixture review").waitFor();
  assert.deepEqual(errors, []);
  await canvas.keyboard.press("Escape");
  await canvas.locator(".agent-modes").getByText("Board").click();
  await canvas.getByText("＋ New task").click();
  await canvas.getByLabel("Task instructions").fill("Implement team fixture");
  await canvas.getByText("Save & launch ↗").click();
  await canvas.getByLabel("Model ID").fill("sample-model");
  await canvas.locator(".team-switch").getByText("Team").click();
  await canvas.locator(".team-setup").getByText("Debug",{exact:true}).click();
  assert(await canvas.getByLabel("Create Git worktree").isChecked());
  await canvas.getByText("Launch lead ↗").click();
  await canvas.locator(".agent-window:visible").getByTitle("Minimize to card").click();
  await canvas.locator(".task-title").getByText("Implement team fixture").click();
  await canvas.getByText("Clean working tree").waitFor();
  await canvas.locator(".workspace-side").getByText("Team",{exact:true}).click();
  await canvas.getByText(/Isolated branch/).waitFor();
  await canvas.getByLabel("Message team").fill("Fixture team check");
  await canvas.locator(".task-team").getByText("Send",{exact:true}).click();
  await canvas.locator(".task-log").getByText(/Fixture team check/).waitFor();
  await canvas.getByText("Manual handoff").click();
  await canvas.getByLabel("Handoff summary").fill("Plan ready");
  await canvas.getByLabel("Investigate and fix assignment").fill("Find the defect");
  await canvas.getByLabel("Regression tests assignment").fill("Test coverage");
  await canvas.getByText("Complete role").click();
  await canvas.locator(".task-team").getByText("Find the defect",{exact:true}).waitFor();
  assert.deepEqual(errors, []);
  console.log("Measured live updates (ms)", latencies);
} finally {
  await browser?.close();
  rmSync(home, { recursive: true, force: true });
}
