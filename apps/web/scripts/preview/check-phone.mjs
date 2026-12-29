// Checks Imperium as a phone app with sample API answers: installable, alerts
// on and off, a real push through the service worker, a tapped alert, no
// connection, and an ended session. Dev-only.
// The browser here cannot reach Google's push service, so the subscription is a
// stand-in; everything after it is the real code.
import { createRequire } from "node:module";
import { fixturesFor } from "./fixtures.mjs";

const { chromium } = createRequire(import.meta.url)("playwright");
const BASE = process.env.PREVIEW_URL ?? "http://localhost:3100";
const OUT = process.argv[2];
const UA = {
  android: "Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Mobile Safari/537.36",
  iphone: "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.1 Mobile/15E148 Safari/604.1",
};
const browser = await chromium.launch({ channel: "chromium" });
let failures = 0;
function check(name, ok, detail = "") {
  if (!ok) failures++;
  console.log(`${ok ? "ok  " : "FAIL"} ${name}${ok ? "" : ` ${detail}`}`);
}

async function phone(who, { ua = "android", theme = "light", width = 390, installed = false } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height: 844 }, deviceScaleFactor: 2, isMobile: width < 800, hasTouch: width < 800, colorScheme: theme, userAgent: width < 800 ? UA[ua] : undefined });
  await ctx.grantPermissions(["notifications"], { origin: BASE });
  await ctx.addInitScript(([installed]) => {
    if (installed) Object.defineProperty(navigator, "standalone", { value: true });
    const key = "test.sub";
    const make = (k) => ({
      endpoint: "https://fcm.googleapis.com/fcm/send/preview",
      options: { applicationServerKey: k },
      toJSON: () => ({ keys: { p256dh: "p", auth: "a" } }),
      unsubscribe: async () => (localStorage.removeItem(key), true),
    });
    const saved = () => (localStorage.getItem(key) ? make(Uint8Array.from(JSON.parse(localStorage.getItem(key))).buffer) : null);
    PushManager.prototype.getSubscription = async () => saved();
    PushManager.prototype.subscribe = async (o) => (localStorage.setItem(key, JSON.stringify([...o.applicationServerKey])), saved());
    Object.defineProperty(Notification, "permission", { get: () => "granted" });
    Notification.requestPermission = async () => "granted";
  }, [installed]);
  const data = fixturesFor(who);
  const calls = [];
  const state = { signedOut: false };
  await ctx.route("**/api/**", (route) => {
    const r = route.request();
    const path = new URL(r.url()).pathname.replace(/^\/api\/(proxy)?/, "");
    if (r.method() !== "GET") {
      calls.push([path, r.postData() ? JSON.parse(r.postData()) : null]);
      if (path === "/push/test") return route.fulfill({ json: { sent: true, error: null } });
      return route.fulfill({ status: 204 });
    }
    if (state.signedOut) return route.fulfill({ status: 401, json: { error: { code: "unauthenticated", message: "Sign in" } } });
    if (path === "/notifications/n-task") return route.fulfill({ json: { id: "n-task", kind: "x", record_type: "instructions", record_id: null, title: "t", read_at: null, created_at: new Date().toISOString() } });
    if (path in data) return route.fulfill({ json: data[path] });
    return route.fulfill({ status: 404, json: { error: { code: "not_found", message: "Not in the preview sample" } } });
  });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => check("no page error", false, e.message));
  return { ctx, page, calls, state };
}
const shot = async (page, name) => {
  if (!OUT) return;
  await page.waitForTimeout(700);
  await page.screenshot({ path: `${OUT}/${name}.png` });
};

// Android, staff
{
  const { ctx, page, calls, state } = await phone("staff");
  await page.goto(`${BASE}/open`);
  await page.waitForURL("**/today");
  check("the app opens on the person's first screen", true);
  await page.getByText("Get Imperium's alerts on this phone").waitFor();
  await shot(page, "1-today-prompt");
  await page.getByText("Get Imperium's alerts on this phone").click();
  await page.waitForURL("**/phone");
  const cdp = await ctx.newCDPSession(page);
  const { errors } = await cdp.send("Page.getAppManifest");
  check("manifest has no errors", errors.length === 0, JSON.stringify(errors));
  const { installabilityErrors } = await cdp.send("Page.getInstallabilityErrors");
  const real = installabilityErrors.filter((e) => e.errorId !== "in-incognito");
  check("installable", real.length === 0, JSON.stringify(real));
  await page.evaluate(() => navigator.serviceWorker.ready);
  await page.getByRole("button", { name: "Switch alerts on" }).click();
  await page.getByText("On for this device", { exact: true }).waitFor();
  const added = calls.find(([p]) => p === "/push/devices");
  check("the device is saved", added?.[1].label === "Android phone" && added[1].endpoint.startsWith("https://"), JSON.stringify(added));
  await page.getByRole("button", { name: "Send a test alert" }).click();
  await page.getByText("It should appear").waitFor();
  await shot(page, "2-alerts-on-android");

  // A push, delivered to the real service worker by the browser.
  const id = await new Promise((done) => {
    cdp.on("ServiceWorker.workerRegistrationUpdated", (e) => e.registrations[0] && done(e.registrations[0].registrationId));
    void cdp.send("ServiceWorker.enable");
  });
  const push = (data) => cdp.send("ServiceWorker.deliverPushMessage", { origin: BASE, registrationId: id, data });
  await push(JSON.stringify({ body: "You have a new task", url: "/open?alert=n-task", tag: "n-task", unread: 3 }));
  await push("not json");
  await page.waitForTimeout(800);
  const shown = await page.evaluate(async () => (await (await navigator.serviceWorker.ready).getNotifications()).map((n) => [n.title, n.body, n.data.url]));
  check("alerts are shown", JSON.stringify(shown.sort()) === JSON.stringify([["Imperium", "You have a new alert", "/open"], ["Imperium", "You have a new task", "/open?alert=n-task"]]), JSON.stringify(shown));

  await page.goto(`${BASE}/open?alert=n-task`);
  await page.waitForURL("**/instructions");
  check("a tapped alert opens its page and is marked read", calls.some(([p, b]) => p === "/notifications/read" && b.ids?.[0] === "n-task"));

  await ctx.setOffline(true);
  await page.goto(`${BASE}/tasks`).catch(() => null);
  check("no connection shows the plain page", await page.getByText("No connection").isVisible());
  await ctx.setOffline(false);

  await page.goto(`${BASE}/phone`);
  await page.getByText("On for this device", { exact: true }).waitFor();
  calls.length = 0;
  await page.getByRole("button", { name: "More" }).click();
  await page.getByRole("button", { name: "Sign out" }).last().click();
  await page.waitForURL("**/sign-in**");
  check("signing out stops this device's alerts", calls[0]?.[0] === "/push/devices/remove" && calls.at(-1)[0] === "session/sign-out", JSON.stringify(calls));
  await page.goto(`${BASE}/today`);
  await page.waitForTimeout(1500);
  check("signing in again brings them back", calls.at(-1)[0] === "/push/devices", JSON.stringify(calls));

  state.signedOut = true;
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await page.waitForURL("**/sign-in?next=%2Ftoday");
  check("an ended session asks to sign in", true);
  await ctx.close();
}
// iPhone: in Safari, then in the installed app
{
  const { ctx, page } = await phone("staff", { ua: "iphone" });
  await page.goto(`${BASE}/phone`, { waitUntil: "networkidle" });
  check("iPhone browser explains the Home Screen first", (await page.getByText("Add to Home Screen").isVisible()) && !(await page.getByRole("button", { name: "Switch alerts on" }).isVisible()));
  await shot(page, "3-iphone-install-steps");
  await ctx.close();
  const app = await phone("founder", { ua: "iphone", theme: "dark", installed: true });
  await app.page.goto(`${BASE}/phone`, { waitUntil: "networkidle" });
  check("installed iPhone app can switch alerts on", await app.page.getByRole("button", { name: "Switch alerts on" }).isEnabled());
  await shot(app.page, "4-iphone-app-dark");
  await app.ctx.close();
}
// Computer: the menu entry
{
  const { ctx, page } = await phone("staff", { width: 1440 });
  await ctx.addInitScript(() => localStorage.setItem("imperium.nav.compact", "0"));
  await page.goto(`${BASE}/today`, { waitUntil: "networkidle" });
  check("no phone prompt on a computer", !(await page.getByText("alerts on this phone").isVisible()));
  await page.getByRole("link", { name: "Phone app" }).click();
  await page.waitForURL("**/phone");
  await shot(page, "5-computer");
  await ctx.close();
}
await browser.close();
process.exit(failures ? 1 : 0);
