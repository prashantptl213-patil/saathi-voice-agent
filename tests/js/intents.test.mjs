// Local intent parser and hand-off links. Run: node --test tests/js
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import * as link from "../../frontend/js/actions/handoff.js";
import { DEVICE, parse } from "../../frontend/js/actions/intents.js";
import { icsEvent } from "../../frontend/js/features/share.js";

const { cases } = JSON.parse(readFileSync(new URL("../fixtures/intents.json", import.meta.url), "utf8"));
const NOW = new Date(2026, 10, 26, 10, 0);   // Thu 26 Nov 2026, 10:00 local

const book = (entries = {}) => ({ get: (n) => entries[n.toLowerCase()] || null, names: Object.keys(entries) });

for (const c of cases) {
  test(`parse: ${c.text}`, () => {
    const r = parse(c.text, { now: NOW, platform: "desktop", ua: "", contacts: book(c.contacts) });
    if (c.action === null) { assert.equal(r, null); return; }
    assert.ok(r, "no intent");
    assert.equal(r.action, c.action);
    if ("target" in c) assert.equal(r.target, c.target);
    if (c.status) assert.equal(r.status, c.status);
    for (const [k, v] of Object.entries(c.params || {})) assert.deepEqual(r.params[k], v, `params.${k}`);
    assert.equal(DEVICE.has(r.action), !!c.device, "device flag");
    if (c.when) {
      const s = new Date(r.params.start);
      const days = Math.round((new Date(s.getFullYear(), s.getMonth(), s.getDate()) - new Date(2026, 10, 26)) / 86400000);
      assert.equal(days, c.when.dayOffset, "day");
      if ("hour" in c.when) assert.equal(s.getHours(), c.when.hour, "hour");
      assert.equal(r.params.allDay, !!c.when.allDay, "all day");
    }
    for (const k of ["action", "target", "params", "fallbackUrl", "status"]) assert.ok(k in r, `missing ${k}`);
  });
}

test("phone numbers", () => {
  assert.equal(link.phoneNumber("98765 43210"), "+919876543210");
  assert.equal(link.phoneNumber("+91 98765-43210"), "+919876543210");
  assert.equal(link.phoneNumber("09876543210"), "+919876543210");
  assert.equal(link.phoneNumber("100"), "100");
  assert.equal(link.phoneNumber("Rahul"), "");
});

test("links", () => {
  assert.equal(link.whatsappUrl("+919876543210", "hi there"), "https://wa.me/919876543210?text=hi%20there");
  assert.equal(link.smsUrl("+919876543210", "ok", "Android"), "sms:+919876543210?body=ok");
  assert.equal(link.smsUrl("+919876543210", "ok", "iPhone"), "sms:+919876543210&body=ok");
  assert.equal(link.mapsUrl("MG Road", "android"), "google.navigation:q=MG%20Road");
  assert.equal(link.mapsUrl("MG Road", "desktop"), "https://www.google.com/maps/dir/?api=1&destination=MG%20Road");
  assert.equal(link.upiUrl({ vpa: "shop@okaxis", name: "Shop", amount: 200, note: "tea" }),
    "upi://pay?pa=shop%40okaxis&pn=Shop&am=200.00&cu=INR&tn=tea");
  assert.match(link.rideUrl("ola", "", "android"), /^intent:\/\/#Intent;action=android\.intent\.action\.MAIN;category=android\.intent\.category\.LAUNCHER;package=com\.olacabs\.customer;/);
  assert.match(link.rideUrl("ola", "", "mobile-web", "Android"), /^intent:\/\/app\/launch#Intent;scheme=olacabs;package=com\.olacabs\.customer;/);
  assert.equal(link.rideUrl("rapido", "", "mobile-web", "Android"), "https://www.rapido.bike/");
  // Saathi app: the home screen. Chrome: a deep link (Chrome won't open an app's home screen), or the website.
  assert.equal(link.appUrl({ pkg: "com.whatsapp", web: "https://web.whatsapp.com" }, "android"),
    "intent://#Intent;action=android.intent.action.MAIN;category=android.intent.category.LAUNCHER;package=com.whatsapp;" +
    "S.browser_fallback_url=https%3A%2F%2Fweb.whatsapp.com;end");
  assert.equal(link.appUrl({ pkg: "com.whatsapp", web: "https://web.whatsapp.com" }, "mobile-web", "Android"),
    "intent://send#Intent;scheme=whatsapp;package=com.whatsapp;S.browser_fallback_url=https%3A%2F%2Fweb.whatsapp.com;end");
  assert.equal(link.appUrl({ pkg: "com.google.android.calculator" }, "mobile-web", "Android"), null);   // needs the Saathi app
  assert.equal(link.appUrl({ pkg: "com.google.android.dialer" }, "mobile-web", "Android"), "tel:");
  assert.equal(link.appUrl({ pkg: "in.amazon.mShop.android.shopping", web: "https://www.amazon.in" }, "mobile-web", "Android"), "https://www.amazon.in");
  assert.equal(link.rideUrl("ola", "", "desktop"), "https://book.olacabs.com/");
  assert.equal(link.platform("Mozilla/5.0 (Linux; Android 14) SaathiAndroid/1.0"), "android");
  assert.equal(link.platform("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0)"), "mobile-web");
  assert.equal(link.platform("Mozilla/5.0 (Windows NT 10.0; Win64; x64)"), "desktop");
});

test("ics file", () => {
  const ics = icsEvent({ title: "Tea, with Rahul", start: new Date(Date.UTC(2026, 10, 27, 11, 30)), end: new Date(Date.UTC(2026, 10, 27, 12, 30)),
    now: new Date(Date.UTC(2026, 10, 26)) });
  assert.match(ics, /DTSTART:20261127T113000Z\r\n/);
  assert.match(ics, /SUMMARY:Tea\\, with Rahul\r\n/);
  assert.ok(ics.startsWith("BEGIN:VCALENDAR\r\n") && ics.endsWith("END:VCALENDAR\r\n"));
});
