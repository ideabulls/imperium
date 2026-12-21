// Clicks every sidebar link as founder and as staff (sample API answers) and
// reports any page that throws in the browser. Dev-only.
import { createRequire } from "node:module";
import { fixturesFor } from "./fixtures.mjs";

const { chromium } = createRequire(import.meta.url)("playwright");
const BASE = process.env.PREVIEW_URL ?? "http://localhost:3100";
const browser = await chromium.launch();
let failures = 0;
for (const who of ["founder", "staff"]) {
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  await ctx.addInitScript(() => localStorage.setItem("imperium.nav.compact", "0"));
  const data = fixturesFor(who);
  await ctx.route("**/api/proxy/**", (route) => {
    const key = new URL(route.request().url()).pathname.replace(/^\/api\/proxy/, "");
    if (key in data) return route.fulfill({ json: data[key] });
    return route.fulfill({ status: 404, json: { error: { code: "not_found", message: "Not in the preview sample" } } });
  });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(`${BASE}${who === "founder" ? "/radar" : "/today"}`, { waitUntil: "networkidle" });
  const hrefs = await page.locator('aside nav a').evaluateAll((as) => as.map((a) => a.getAttribute("href")));
  for (const href of hrefs) {
    await page.locator(`aside nav a[href="${href}"]`).click();
    await page.waitForURL(`**${href}`);
    await page.waitForLoadState("networkidle");
    const current = await page.locator('aside nav a[aria-current="page"]').getAttribute("href");
    const ok = current === href && errors.length === 0;
    if (!ok) failures++;
    console.log(`${who.padEnd(8)} ${href.padEnd(18)} ${ok ? "ok" : `FAIL active=${current} ${errors.join("; ")}`}`);
    errors.length = 0;
  }
  await ctx.close();
}
await browser.close();
process.exit(failures ? 1 : 0);
