"use strict";
// A Wander service workere: a héj (oldal, stílus, script) és minden megnyitott API-válasz internet nélkül is megjelenik.
// Az adat "mentett adat, <idő>" jelzéssel megy ki (X-Wander-Mentett); iráshoz (POST) nincs offline mód.
const HEJ = "wander-hej-v3", ADAT = "wander-adat-v1";
const HEJ_FAJLOK = ["/", "/app.css", "/app.js", "/ikon.svg", "/haven.js"];

self.addEventListener("install", e => e.waitUntil(caches.open(HEJ).then(c => c.addAll(HEJ_FAJLOK)).then(() => self.skipWaiting())));
self.addEventListener("activate", e => e.waitUntil(
  caches.keys().then(ks => Promise.all(ks.filter(k => k !== HEJ && k !== ADAT).map(k => caches.delete(k)))).then(() => self.clients.claim())));

self.addEventListener("fetch", e => {
  const r = e.request, u = new URL(r.url);
  if (r.method !== "GET" || u.origin !== location.origin) return;
  if (u.pathname.startsWith("/api/")) e.respondWith(adat(r));
  else if (HEJ_FAJLOK.includes(u.pathname)) e.respondWith(hej(r));
});

async function hej(r) {
  const c = await caches.open(HEJ);
  try {
    const v = await fetch(r, { cache: "no-store" });
    if (v.ok) await c.put(r, v.clone());
    return v;
  } catch (err) {
    const m = await c.match(r, { ignoreSearch: true });
    if (m) return m;
    throw err;
  }
}

async function adat(r) {
  const c = await caches.open(ADAT);
  try {
    const v = await fetch(r, { cache: "no-store" });
    if (v.ok) {
      const fej = new Headers(v.headers);
      fej.set("X-Wander-Mentve", new Date().toISOString());
      await c.put(r.url, new Response(await v.clone().blob(), { status: 200, headers: fej }));
    }
    return v;
  } catch (err) {
    const m = await c.match(r.url);
    if (m) {
      const fej = new Headers(m.headers);
      fej.set("X-Wander-Mentett", m.headers.get("X-Wander-Mentve") || new Date(0).toISOString());
      return new Response(await m.blob(), { status: 200, headers: fej });
    }
    return new Response(JSON.stringify({ hiba: "Nincs kapcsolat, és ehhez nincs mentett adat." }), { status: 503, headers: { "Content-Type": "application/json; charset=utf-8" } });
  }
}
