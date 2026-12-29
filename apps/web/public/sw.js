// Imperium's service worker: shows alerts, opens the right page when one is
// tapped, and shows a plain page when there is no connection. It keeps no
// company data on the phone.
const OFFLINE = "/offline.html";
const CACHE = "imperium-offline-v1";

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.add(new Request(OFFLINE, { cache: "reload" }))).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (e) => {
  if (e.request.mode !== "navigate") return;
  e.respondWith(fetch(e.request).catch(() => caches.match(OFFLINE)));
});

self.addEventListener("push", (e) => {
  let m = {};
  try {
    m = e.data ? e.data.json() : {};
  } catch {
    // Still show something: a browser takes the permission away after silent alerts.
  }
  const work = [
    self.registration.showNotification("Imperium", {
      body: m.body || "You have a new alert",
      tag: m.tag || "imperium",
      icon: "/icons/icon-192.png",
      badge: "/icons/badge-96.png",
      data: { url: m.url || "/open" },
    }),
  ];
  if (typeof m.unread === "number" && self.navigator.setAppBadge) {
    work.push(self.navigator.setAppBadge(m.unread).catch(() => undefined));
  }
  // An open Imperium window refreshes its bell.
  work.push(self.clients.matchAll({ type: "window" }).then((all) => all.forEach((c) => c.postMessage("imperium.alert"))));
  e.waitUntil(Promise.all(work));
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const url = new URL(e.notification.data?.url || "/open", self.location.origin);
  if (url.origin !== self.location.origin) return;
  e.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then(async (all) => {
      const open = all[0];
      if (!open) return self.clients.openWindow(url.href);
      try {
        await open.focus();
        await open.navigate(url.href);
      } catch {
        return self.clients.openWindow(url.href);
      }
    }),
  );
});
