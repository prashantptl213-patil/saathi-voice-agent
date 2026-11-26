// Links that hand a task to another app: phone, SMS, WhatsApp, email, Google Maps, Uber/Ola/Rapido, UPI.
// Plain URI schemes and public deep links only; no APIs, no keys. Pure functions (tested in tests/js).

/** "android" = Saathi's Android app, "mobile-web" = a phone browser, "desktop" = everything else. */
export function platform(ua = globalThis.navigator?.userAgent || "") {
  if (/SaathiAndroid/.test(ua)) return "android";
  if (/Android|iPhone|iPad|iPod|Mobile/i.test(ua)) return "mobile-web";
  return "desktop";
}

export const isAndroid = (ua = globalThis.navigator?.userAgent || "") => /Android/i.test(ua);
export const isIOS = (ua = globalThis.navigator?.userAgent || "") => /iPhone|iPad|iPod/i.test(ua);

const enc = encodeURIComponent;

/** "98765 43210" -> "+919876543210"; short numbers (100, 1098) stay as they are. "" if it isn't a number. */
export function phoneNumber(s) {
  const raw = String(s || "").trim();
  const digits = raw.replace(/\D/g, "");
  if (digits.length < 3 || digits.length > 15 || /[a-z]/i.test(raw.replace(/^(tel:)/i, ""))) return "";
  if (raw.startsWith("+")) return "+" + digits;
  if (digits.length === 10 && /^[6-9]/.test(digits)) return "+91" + digits;           // Indian mobile
  if (digits.length === 11 && digits.startsWith("0")) return "+91" + digits.slice(1); // 0 + mobile / STD
  if (digits.length === 12 && digits.startsWith("91")) return "+" + digits;
  return digits;
}

export const isVpa = (s) => /^[\w.-]{2,256}@[a-z][a-z0-9]{1,63}$/i.test(String(s || "").trim());
export const isEmail = (s) => /^[^\s@]+@[^\s@]+\.[a-z]{2,}$/i.test(String(s || "").trim());

export const telUrl = (phone) => `tel:${phone}`;

// Android takes ?body=, iOS wants &body=
export function smsUrl(phone, body = "", ua) {
  if (!body) return `sms:${phone}`;
  return `sms:${phone}${isIOS(ua) ? "&" : "?"}body=${enc(body)}`;
}

// No number: WhatsApp opens its own contact picker with the text filled in.
export function whatsappUrl(phone, text = "") {
  const to = String(phone || "").replace(/\D/g, "");
  const q = text ? `?text=${enc(text)}` : "";
  return `https://wa.me/${to}${q}`;
}

export function mailUrl(to = "", subject = "", body = "") {
  const q = [subject && `subject=${enc(subject)}`, body && `body=${enc(body)}`].filter(Boolean).join("&");
  return `mailto:${to}${q ? "?" + q : ""}`;
}

export const mapsWebUrl = (dest) => `https://www.google.com/maps/dir/?api=1&destination=${enc(dest)}`;

/** Turn-by-turn in the Maps app on Android, the Maps website everywhere else. */
export function mapsUrl(dest, plat = platform(), ua) {
  return plat === "android" || (plat === "mobile-web" && isAndroid(ua)) ? `google.navigation:q=${enc(dest)}` : mapsWebUrl(dest);
}

// Ride apps. Uber's universal link takes the drop-off; Ola and Rapido links only open the app,
// so the card copies the destination for pasting.
export const RIDE_APPS = {
  uber: { name: "Uber", pkg: "com.ubercab", web: "https://m.uber.com/" },
  ola: { name: "Ola", pkg: "com.olacabs.customer", web: "https://book.olacabs.com/" },
  rapido: { name: "Rapido", pkg: "com.rapido.passenger", web: "https://www.rapido.bike/" },
};

export function rideUrl(app, dest, plat = platform(), ua) {
  const a = RIDE_APPS[app];
  if (!a) return "";
  if (app === "uber") {
    return `https://m.uber.com/ul/?action=setPickup&pickup=my_location${dest ? `&dropoff[formatted_address]=${enc(dest)}` : ""}`;
  }
  // an intent: link opens the installed app, or the website if it isn't installed (Chrome and the Saathi app)
  if (plat === "android" || (plat === "mobile-web" && isAndroid(ua))) {
    return `intent://#Intent;package=${a.pkg};S.browser_fallback_url=${enc(a.web)};end`;
  }
  return a.web;
}

/** upi://pay link (NPCI's deep-link format). Opens any UPI app on a phone; on a computer it goes in a QR code. */
export function upiUrl({ vpa, name = "", amount = null, note = "" }) {
  const p = [`pa=${enc(String(vpa).trim())}`];
  if (name) p.push(`pn=${enc(name)}`);
  if (amount != null && Number(amount) > 0) p.push(`am=${Number(amount).toFixed(2)}`);
  p.push("cu=INR");
  if (note) p.push(`tn=${enc(note.slice(0, 50))}`);
  return `upi://pay?${p.join("&")}`;
}

/** Google Calendar's "new event" page with the fields filled in (a link, not an API). */
export function googleCalendarUrl({ title, start, end, allDay = false, details = "", location = "" }) {
  const p2 = (n) => String(n).padStart(2, "0");
  const f = (d) => (allDay ? `${d.getFullYear()}${p2(d.getMonth() + 1)}${p2(d.getDate())}`   // all-day: local date
    : d.toISOString().replace(/[-:]/g, "").replace(/\.\d{3}/, ""));
  const p = [`action=TEMPLATE`, `text=${enc(title)}`, `dates=${f(start)}/${f(end)}`];
  if (details) p.push(`details=${enc(details)}`);
  if (location) p.push(`location=${enc(location)}`);
  return `https://calendar.google.com/calendar/render?${p.join("&")}`;
}
