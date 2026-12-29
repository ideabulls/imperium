"use client";

import { api } from "./api";

// Installing Imperium on a phone, and this device's alerts.

export type PushStatus = { configured: boolean; public_key: string | null };
type InstallEvent = Event & { prompt: () => Promise<void>; userChoice: Promise<{ outcome: "accepted" | "dismissed" }> };
declare global {
  interface Window {
    imperiumInstall?: InstallEvent | null;
  }
}

// Runs in <head>: Chrome offers the install only once, often before the app has loaded.
export const INSTALL_SCRIPT = `addEventListener("beforeinstallprompt",function(e){e.preventDefault();window.imperiumInstall=e;dispatchEvent(new Event("imperium.install"))});addEventListener("appinstalled",function(){window.imperiumInstall=null;dispatchEvent(new Event("imperium.install"))});`;

// An iPad reports itself as a Mac, but a Mac has no touch screen.
export const isApple = () => /iPhone|iPad|iPod/.test(navigator.userAgent) || (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1);
export const isPhone = () => isApple() || /Android/.test(navigator.userAgent);
export const isInstalled = () =>
  window.matchMedia("(display-mode: standalone)").matches || (navigator as Navigator & { standalone?: boolean }).standalone === true;
export const canAlert = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;

function deviceLabel() {
  const ua = navigator.userAgent;
  if (/iPhone|iPod/.test(ua)) return "iPhone";
  if (isApple()) return "iPad";
  if (/Android/.test(ua)) return /Mobile/.test(ua) ? "Android phone" : "Android tablet";
  if (/Windows/.test(ua)) return "Windows computer";
  if (/Macintosh/.test(ua)) return "Mac";
  return "Computer";
}

export function startWorker() {
  if (!("serviceWorker" in navigator)) return;
  navigator.serviceWorker.register("/sw.js", { scope: "/", updateViaCache: "none" }).catch(() => null);
}

export function showCount(unread: number) {
  // Refused where the app is not installed, which is fine.
  (unread ? navigator.setAppBadge?.(unread) : navigator.clearAppBadge?.())?.catch(() => undefined);
}

// Remembered per person, so alerts come back by themselves after they sign in again.
const key = (userId: string) => `imperium.alerts.${userId}`;

const toKey = (text: string) => Uint8Array.from(atob(text.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));

function sameKey(sub: PushSubscription, wanted: Uint8Array) {
  const has = sub.options.applicationServerKey;
  if (!has) return false;
  const a = new Uint8Array(has);
  return a.length === wanted.length && a.every((v, i) => v === wanted[i]);
}

async function subscribe(publicKey: string) {
  const worker = await navigator.serviceWorker.ready;
  const wanted = toKey(publicKey);
  let sub = await worker.pushManager.getSubscription();
  if (sub && !sameKey(sub, wanted)) {
    await sub.unsubscribe();
    sub = null;
  }
  sub ??= await worker.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: wanted });
  const keys = sub.toJSON().keys ?? {};
  await api.post("/push/devices", { endpoint: sub.endpoint, p256dh: keys.p256dh, auth: keys.auth, label: deviceLabel() });
}

async function current() {
  if (!canAlert()) return null;
  const worker = await navigator.serviceWorker.getRegistration("/");
  return (await worker?.pushManager.getSubscription()) ?? null;
}

export async function alertsOn(userId: string) {
  return canAlert() && Notification.permission === "granted" && localStorage.getItem(key(userId)) === "on" && !!(await current());
}

// Must be called straight from a tap: iPhones refuse to ask for permission otherwise.
export async function switchOn(userId: string, publicKey: string) {
  const answer = await Notification.requestPermission();
  if (answer !== "granted") throw new Error("Alerts are blocked for Imperium. Allow them in this device's notification settings, then try again.");
  await subscribe(publicKey);
  localStorage.setItem(key(userId), "on");
}

async function forget() {
  const sub = await current();
  if (!sub) return;
  await api.post("/push/devices/remove", { endpoint: sub.endpoint }).catch(() => null);
  await sub.unsubscribe();
}

export async function switchOff(userId: string) {
  localStorage.removeItem(key(userId));
  await forget();
}

// Signing out stops alerts on this device until the same person signs in again.
export const pauseAlerts = () => forget().catch(() => null);

// Each time the app opens: browsers replace their alert address now and then,
// and on a shared phone the alerts must follow whoever is signed in.
export async function refreshAlerts(userId: string) {
  if (!canAlert() || Notification.permission !== "granted") return;
  if (localStorage.getItem(key(userId)) !== "on") return forget();
  const s = await api.get<PushStatus>("/push");
  if (s.configured && s.public_key) await subscribe(s.public_key);
}

export async function sendTest() {
  const sub = await current();
  if (!sub) throw new Error("Switch alerts on first.");
  return api.post<{ sent: boolean; error: string | null }>("/push/test", { endpoint: sub.endpoint });
}
