// Local diagnostic only. Machine speed varies, so this is not a CI timing assertion.
import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { chromium } from "playwright";

const home = mkdtempSync(join(tmpdir(), "stats-benchmark-"));
const report = join(home, "large.html");
let browser;
try {
  execFileSync(process.env.PYTHON || "python3", [
    "-c",
    "import sys; sys.path[:0] = ['scripts', 'src']; from benchmark import benchmark; from pathlib import Path; benchmark(50000, Path(sys.argv[1]))",
    report,
  ], { cwd: fileURLToPath(new URL("../../../", import.meta.url)), stdio: "inherit" });
  browser = await chromium.launch();
  const page = await browser.newPage();
  for (let i = 0; i < 3; i++) {
    let start = Date.now();
    await page.goto(pathToFileURL(report).href);
    await page.waitForSelector(".ws-home");
    const homeMs = Date.now() - start;
    await page.keyboard.press("Control+k");
    await page.waitForSelector(".ws-results");
    const searchMs = await page.evaluate(async () => {
      const input = document.querySelector(".ws-search input");
      const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
      const times = [];
      // Common matches, no hits and rare matches deep in the history.
      for (const term of ["codex","claude","xxx","codex:498","codex:4999","codex:49998","codex","xxx"]) {
        await new Promise(requestAnimationFrame);
        const start = performance.now();
        set.call(input, term);
        input.dispatchEvent(new Event("input", { bubbles: true }));
        await Promise.resolve();
        document.querySelector(".ws-results").getBoundingClientRect();
        times.push(Math.round(performance.now() - start));
      }
      document.querySelector(".ws-search").close();
      return times;
    });
    start = Date.now();
    await page.click("[data-view-button=projects]");
    await page.waitForSelector(".ws-projects .ws-row");
    console.log({ homeMs, searchMs, projectsMs: Date.now() - start });
    await page.click("[data-view-button=summary]");
  }
} finally {
  await browser?.close();
  rmSync(home, { recursive: true, force: true });
}
