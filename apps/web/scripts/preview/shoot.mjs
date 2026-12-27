// Preview harness: photographs screens with sample API answers so no staging
// data is touched. Dev-only; not part of the app or its build.
// Usage: pnpm build && node scripts/preview/shoot.mjs <out-dir> (app served on PREVIEW_URL, default http://localhost:3100)
import { createRequire } from "node:module";

// Playwright is not an app dependency; use the copy installed on the machine.
const { chromium } = createRequire(import.meta.url)("playwright");
import { fixturesFor } from "./fixtures.mjs";

const BASE = process.env.PREVIEW_URL ?? "http://localhost:3100";
const OUT = process.argv[2] ?? "preview-shots";

const SIZES = { desktop: { width: 1440, height: 900 }, tablet: { width: 1024, height: 768 }, phone: { width: 390, height: 844 } };

async function shoot(browser, { name, who, path, size, theme, prefs = {}, act, full }) {
  const ctx = await browser.newContext({ viewport: SIZES[size], deviceScaleFactor: 2, colorScheme: theme, isMobile: size === "phone", hasTouch: size === "phone" });
  await ctx.addInitScript((p) => {
    for (const [k, v] of Object.entries(p)) localStorage.setItem(k, v);
  }, { "imperium.theme": theme, ...prefs });
  const data = who ? fixturesFor(who) : {};
  await ctx.route("**/api/proxy/**", (route) => {
    const url = new URL(route.request().url());
    const key = url.pathname.replace(/^\/api\/proxy/, "");
    if (key in data) return route.fulfill({ json: data[key] });
    if (key === "/auth/setup") return route.fulfill({ json: { needs_setup: false } });
    return route.fulfill({ status: 404, json: { error: { code: "not_found", message: "Not in the preview sample" } } });
  });
  const page = await ctx.newPage();
  await page.goto(BASE + path, { waitUntil: "networkidle" });
  if (act) await act(page);
  await page.evaluate(() => {
    const tag = document.createElement("div");
    tag.textContent = "Preview · sample data";
    tag.style.cssText = "position:fixed;right:12px;bottom:72px;z-index:99;background:#7956f3;color:#fff;font:600 11px/1 Inter,sans-serif;padding:6px 9px;border-radius:999px;opacity:.9";
    document.body.appendChild(tag);
  });
  await page.waitForTimeout(1200);
  await page.screenshot({ path: `${OUT}/${name}.png`, fullPage: !!full });
  await ctx.close();
}

const STAGES = {
  1: [
    { name: "01-founder-desktop-light", who: "founder", path: "/radar", size: "desktop", theme: "light", prefs: { "imperium.nav.compact": "0" } },
    { name: "02-founder-desktop-dark", who: "founder", path: "/radar", size: "desktop", theme: "dark", prefs: { "imperium.nav.compact": "0" } },
    { name: "03-founder-compact-notifications-light", who: "founder", path: "/radar", size: "desktop", theme: "light", prefs: { "imperium.nav.compact": "1" },
      act: (p) => p.locator("aside").getByRole("button", { name: /Notifications/ }).click() },
    { name: "04-founder-tablet-dark", who: "founder", path: "/radar", size: "tablet", theme: "dark" },
    { name: "05-founder-phone-light", who: "founder", path: "/radar", size: "phone", theme: "light" },
    { name: "06-staff-phone-light", who: "staff", path: "/today", size: "phone", theme: "light" },
    { name: "07-staff-phone-dark", who: "staff", path: "/today", size: "phone", theme: "dark" },
    { name: "08-staff-phone-more-dark", who: "staff", path: "/today", size: "phone", theme: "dark", act: (p) => p.getByRole("button", { name: "More" }).click() },
    { name: "09-staff-desktop-light", who: "staff", path: "/today", size: "desktop", theme: "light", prefs: { "imperium.nav.compact": "0" } },
    { name: "10-sign-in-desktop-light", who: null, path: "/sign-in", size: "desktop", theme: "light" },
    { name: "11-sign-in-phone-dark", who: null, path: "/sign-in", size: "phone", theme: "dark" },
  ],
  2: [
    { name: "01-radar-desktop-light-full", who: "founder", path: "/radar", size: "desktop", theme: "light", full: true, prefs: { "imperium.nav.compact": "0" } },
    { name: "02-radar-desktop-dark-full", who: "founder", path: "/radar", size: "desktop", theme: "dark", full: true, prefs: { "imperium.nav.compact": "0" } },
    { name: "03-radar-phone-light-full", who: "founder", path: "/radar", size: "phone", theme: "light", full: true },
    { name: "04-radar-phone-dark", who: "founder", path: "/radar", size: "phone", theme: "dark" },
    { name: "05-brief-desktop-light-full", who: "founder", path: "/brief", size: "desktop", theme: "light", full: true, prefs: { "imperium.nav.compact": "0" } },
    { name: "06-brief-desktop-dark", who: "founder", path: "/brief", size: "desktop", theme: "dark", prefs: { "imperium.nav.compact": "0" } },
    { name: "07-brief-rules-drawer-light", who: "founder", path: "/brief", size: "desktop", theme: "light", prefs: { "imperium.nav.compact": "0" },
      act: (p) => p.getByRole("button", { name: /rules check/ }).click() },
    { name: "08-brief-phone-light-full", who: "founder", path: "/brief", size: "phone", theme: "light", full: true },
    { name: "09-radar-tablet-light", who: "founder", path: "/radar", size: "tablet", theme: "light" },
  ],
  3: [
    { name: "01-today-phone-light-full", who: "staff", path: "/today", size: "phone", theme: "light", full: true },
    { name: "02-today-phone-dark", who: "staff", path: "/today", size: "phone", theme: "dark" },
    { name: "03-today-desktop-light-full", who: "staff", path: "/today", size: "desktop", theme: "light", full: true, prefs: { "imperium.nav.compact": "0" } },
    { name: "04-today-desktop-dark", who: "staff", path: "/today", size: "desktop", theme: "dark", prefs: { "imperium.nav.compact": "0" } },
    { name: "05-tasks-desktop-light", who: "staff", path: "/tasks", size: "desktop", theme: "light", prefs: { "imperium.nav.compact": "0" } },
    { name: "06-tasks-phone-dark", who: "staff", path: "/tasks", size: "phone", theme: "dark" },
    { name: "07-instructions-phone-light", who: "staff", path: "/instructions", size: "phone", theme: "light", full: true },
    { name: "08-context-desktop-dark", who: "staff", path: "/context", size: "desktop", theme: "dark", prefs: { "imperium.nav.compact": "0" } },
    { name: "09-dailylog-desktop-light", who: "staff", path: "/logs", size: "desktop", theme: "light", full: true, prefs: { "imperium.nav.compact": "0" } },
  ],
  4: [
    { name: "01-strategy-desktop-light-full", who: "founder", path: "/strategy?id=i4", size: "desktop", theme: "light", full: true, prefs: { "imperium.nav.compact": "0" } },
    { name: "02-strategy-desktop-dark", who: "founder", path: "/strategy", size: "desktop", theme: "dark", prefs: { "imperium.nav.compact": "0" } },
    { name: "03-strategy-ask-phone-light", who: "founder", path: "/strategy", size: "phone", theme: "light", act: (p) => p.getByRole("button", { name: "Test an idea" }).click() },
    { name: "04-strategy-phone-dark-full", who: "founder", path: "/strategy?id=i4", size: "phone", theme: "dark", full: true },
    { name: "05-brain-ask-desktop-light", who: "founder", path: "/brain", size: "desktop", theme: "light", full: true, prefs: { "imperium.nav.compact": "0" } },
    { name: "06-brain-ask-desktop-dark", who: "founder", path: "/brain", size: "desktop", theme: "dark", prefs: { "imperium.nav.compact": "0" } },
    { name: "07-brain-knowledge-desktop-light", who: "founder", path: "/brain", size: "desktop", theme: "light", prefs: { "imperium.nav.compact": "0" },
      act: (p) => p.getByRole("tab", { name: "Knowledge" }).click() },
    { name: "08-brain-phone-light-full", who: "founder", path: "/brain", size: "phone", theme: "light", full: true },
    { name: "09-objectives-desktop-dark", who: "founder", path: "/objectives", size: "desktop", theme: "dark", prefs: { "imperium.nav.compact": "0" } },
  ],
  5: [
    { name: "01-queue-desktop-light", who: "founder", path: "/queue", size: "desktop", theme: "light", prefs: { "imperium.nav.compact": "0" } },
    { name: "02-queue-desktop-dark", who: "founder", path: "/queue", size: "desktop", theme: "dark", prefs: { "imperium.nav.compact": "0" } },
    { name: "03-escalations-desktop-light", who: "founder", path: "/escalations", size: "desktop", theme: "light", full: true, prefs: { "imperium.nav.compact": "0" } },
    { name: "04-escalations-phone-dark", who: "founder", path: "/escalations", size: "phone", theme: "dark" },
    { name: "05-meetings-desktop-dark", who: "founder", path: "/meetings", size: "desktop", theme: "dark", prefs: { "imperium.nav.compact": "0" } },
    { name: "06-context-phone-light", who: "staff", path: "/context", size: "phone", theme: "light" },
    { name: "07-queue-phone-light", who: "founder", path: "/queue", size: "phone", theme: "light" },
    { name: "08-skip-link-keyboard-light", who: "founder", path: "/escalations", size: "desktop", theme: "light", prefs: { "imperium.nav.compact": "0" },
      act: (p) => p.keyboard.press("Tab") },
  ],
  records: [
    { name: "01-records-desktop-light", who: "founder", path: "/brain?tab=knowledge&section=business_opportunities", size: "desktop", theme: "light", full: true, prefs: { "imperium.nav.compact": "0" },
      act: (p) => p.getByRole("button", { name: "Add a record" }).click() },
    { name: "02-records-questions-phone-dark", who: "founder", path: "/brain?tab=knowledge&section=open_questions", size: "phone", theme: "dark", full: true },
    { name: "03-records-upload-desktop-light", who: "founder", path: "/brain?tab=knowledge", size: "desktop", theme: "light", prefs: { "imperium.nav.compact": "0" },
      act: (p) => p.getByRole("button", { name: "Upload JSON" }).click() },
    { name: "04-records-access-desktop-light", who: "founder", path: "/settings", size: "desktop", theme: "light", prefs: { "imperium.nav.compact": "0" },
      act: (p) => p.locator("#records").scrollIntoViewIfNeeded() },
    { name: "05-staff-without-access", who: "staff", path: "/brain?tab=knowledge", size: "desktop", theme: "light" },
  ],
  survey: [
    { name: "x00-queue", who: "founder", path: "/queue", size: "desktop", theme: "light", prefs: { "imperium.nav.compact": "0" } },
    { name: "x01-escalations", who: "founder", path: "/escalations", size: "desktop", theme: "light", prefs: { "imperium.nav.compact": "0" } },
    { name: "x02-meetings", who: "founder", path: "/meetings", size: "desktop", theme: "light", prefs: { "imperium.nav.compact": "0" } },
    { name: "x03-context", who: "founder", path: "/context", size: "desktop", theme: "light", prefs: { "imperium.nav.compact": "0" } },
    { name: "x04-people", who: "founder", path: "/people", size: "desktop", theme: "light", prefs: { "imperium.nav.compact": "0" } },
    { name: "x05-settings", who: "founder", path: "/settings", size: "desktop", theme: "light", prefs: { "imperium.nav.compact": "0" } },
    { name: "x06-sales", who: "founder", path: "/sales", size: "desktop", theme: "light", prefs: { "imperium.nav.compact": "0" } },
    { name: "x07-report", who: "founder", path: "/report", size: "desktop", theme: "light", prefs: { "imperium.nav.compact": "0" } },
    { name: "x08-calendar", who: "founder", path: "/calendar", size: "desktop", theme: "light", prefs: { "imperium.nav.compact": "0" } },
    { name: "x09-responsibilities", who: "founder", path: "/responsibilities", size: "desktop", theme: "light", prefs: { "imperium.nav.compact": "0" } },
    { name: "x10-logs", who: "founder", path: "/logs", size: "desktop", theme: "light", prefs: { "imperium.nav.compact": "0" } },
    { name: "x11-week", who: "founder", path: "/week", size: "desktop", theme: "light", prefs: { "imperium.nav.compact": "0" } },
    { name: "x12-archive", who: "founder", path: "/archive", size: "desktop", theme: "light", prefs: { "imperium.nav.compact": "0" } },
    { name: "x13-import", who: "founder", path: "/import", size: "desktop", theme: "light", prefs: { "imperium.nav.compact": "0" } },
    { name: "x14-golive", who: "founder", path: "/golive", size: "desktop", theme: "light", prefs: { "imperium.nav.compact": "0" } },
    { name: "x15-audit", who: "founder", path: "/audit", size: "desktop", theme: "light", prefs: { "imperium.nav.compact": "0" } },
    { name: "x16-profile", who: "founder", path: "/profile", size: "desktop", theme: "light", prefs: { "imperium.nav.compact": "0" } },
    { name: "x17-instructions", who: "founder", path: "/instructions", size: "desktop", theme: "light", prefs: { "imperium.nav.compact": "0" } },
    { name: "x18-tasks", who: "founder", path: "/tasks", size: "desktop", theme: "light", prefs: { "imperium.nav.compact": "0" } },
  ],
};
const SHOTS = STAGES[process.env.STAGE ?? "2"];

const browser = await chromium.launch();
const only = process.env.ONLY;
for (const s of SHOTS) if (!only || s.name.includes(only)) await shoot(browser, s);
await browser.close();
console.log(`Saved ${SHOTS.length} screenshots to ${OUT}`);
