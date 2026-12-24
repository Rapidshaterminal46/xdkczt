import path from "node:path";
import { chromium } from "file:///C:/Users/WXDN/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright/index.mjs";

const root = process.cwd();
const output = path.join(root, "docs", "screenshots");
const browser = await chromium.launch({
  headless: true,
  executablePath: "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
  args: ["--disable-extensions", "--disable-gpu"],
});

for (const [name, tab, height] of [
  ["overview", "overview", 1000],
  ["decision-center", "decision", 1100],
  ["paper-terminal", "terminal", 1050],
]) {
  const page = await browser.newPage({ viewport: { width: 1440, height }, deviceScaleFactor: 1 });
  await page.goto(`http://127.0.0.1:8765/?tab=${tab}`, { waitUntil: "networkidle" });
  await page.locator(".app-shell").waitFor({ state: "visible" });
  await page.waitForTimeout(1200);
  await page.screenshot({ path: path.join(output, `${name}.png`), fullPage: true });
  await page.close();
}

await browser.close();
