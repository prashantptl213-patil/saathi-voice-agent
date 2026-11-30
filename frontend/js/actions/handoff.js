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

// An intent:// link that starts an installed app on Android (Chrome and the Saathi app), or opens `fallback`.
// It needs MAIN + LAUNCHER: with only a package nothing matches, and Android goes straight to the fallback.
export const launchIntent = (pkg, fallback) =>
  `intent://#Intent;action=android.intent.action.MAIN;category=android.intent.category.LAUNCHER;package=${pkg};` +
  `S.browser_fallback_url=${enc(fallback)};end`;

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
  if (plat === "android") return launchIntent(a.pkg, a.web);
  if (plat === "mobile-web" && isAndroid(ua) && app === "ola") return deepIntent("olacabs://app/launch", a.pkg, a.web);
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

// ---- phone apps ("open calculator", "WhatsApp kholo"). key: a kind the Android app can open on any phone
// (calculator, camera...); pkg: the usual package; web: the website on a computer, if there is one.
export const APPS = [
  { key: "calculator", name: "Calculator", pkg: "com.google.android.calculator", said: ["calculator", "calc", "कैलकुलेटर"] },
  { key: "camera", name: "Camera", pkg: "", said: ["camera", "कैमरा"] },
  { key: "clock", name: "Clock", pkg: "com.google.android.deskclock", said: ["clock", "alarm", "alarms", "alarm clock", "ghadi"] },
  { key: "gallery", name: "Gallery", pkg: "", said: ["gallery", "photo gallery"] },
  { key: "contacts", name: "Contacts", pkg: "com.google.android.contacts", said: ["contacts", "contact list"] },
  { key: "messages", name: "Messages", pkg: "com.google.android.apps.messaging", plain: "sms:", said: ["messages", "sms app", "messaging"] },
  { key: "dialer", name: "Phone", pkg: "com.google.android.dialer", plain: "tel:", said: ["phone", "dialer", "phone app", "dial pad", "dialpad"] },
  { key: "calendar", name: "Calendar", pkg: "com.google.android.calendar", web: "https://calendar.google.com", said: ["calendar", "google calendar"] },
  { key: "phone_settings", name: "Phone settings", pkg: "", said: ["phone settings", "mobile settings", "system settings", "android settings"] },
  { key: "music", name: "Music", pkg: "", said: ["music", "music player", "gaane"] },
  { key: "files", name: "Files", pkg: "com.google.android.apps.nbu.files", said: ["file manager", "my files", "files app"] },
  { key: "browser", name: "Chrome", pkg: "com.android.chrome", said: ["chrome", "browser"] },
  { name: "Google Photos", pkg: "com.google.android.apps.photos", web: "https://photos.google.com", said: ["photos", "google photos"] },
  { name: "WhatsApp", pkg: "com.whatsapp", deep: "whatsapp://send", web: "https://web.whatsapp.com", said: ["whatsapp", "whats app", "व्हाट्सऐप"] },
  { name: "YouTube", pkg: "com.google.android.youtube", deep: "vnd.youtube://", web: "https://www.youtube.com", said: ["youtube", "you tube", "यूट्यूब"] },
  { name: "Gmail", pkg: "com.google.android.gm", web: "https://mail.google.com", said: ["gmail", "mail", "email"] },
  { name: "Google Maps", pkg: "com.google.android.apps.maps", plain: "geo:0,0", web: "https://maps.google.com", said: ["maps", "google maps", "map"] },
  { name: "Instagram", pkg: "com.instagram.android", deep: "instagram://app", web: "https://www.instagram.com", said: ["instagram", "insta"] },
  { name: "Facebook", pkg: "com.facebook.katana", deep: "fb://feed", web: "https://www.facebook.com", said: ["facebook", "fb"] },
  { name: "Telegram", pkg: "org.telegram.messenger", deep: "tg://", web: "https://web.telegram.org", said: ["telegram"] },
  { name: "X", pkg: "com.twitter.android", deep: "twitter://timeline", web: "https://x.com", said: ["twitter", "x"] },
  { name: "LinkedIn", pkg: "com.linkedin.android", deep: "linkedin://", web: "https://www.linkedin.com", said: ["linkedin"] },
  { name: "Snapchat", pkg: "com.snapchat.android", deep: "snapchat://", web: "", said: ["snapchat", "snap"] },
  { name: "Spotify", pkg: "com.spotify.music", deep: "spotify://", web: "https://open.spotify.com", said: ["spotify"] },
  { name: "Netflix", pkg: "com.netflix.mediaclient", deep: "nflx://", web: "https://www.netflix.com", said: ["netflix"] },
  { name: "Hotstar", pkg: "in.startv.hotstar", deep: "hotstar://", web: "https://www.hotstar.com", said: ["hotstar", "jiohotstar", "disney hotstar"] },
  { name: "Amazon", pkg: "in.amazon.mShop.android.shopping", web: "https://www.amazon.in", said: ["amazon"] },
  { name: "Flipkart", pkg: "com.flipkart.android", deep: "flipkart://", web: "https://www.flipkart.com", said: ["flipkart"] },
  { name: "Swiggy", pkg: "in.swiggy.android", deep: "swiggy://", web: "https://www.swiggy.com", said: ["swiggy"] },
  { name: "Zomato", pkg: "com.application.zomato", deep: "zomato://", web: "https://www.zomato.com", said: ["zomato"] },
  { name: "Blinkit", pkg: "com.grofers.customerapp", web: "https://blinkit.com", said: ["blinkit"] },
  { name: "Zepto", pkg: "com.zeptoconsumerapp", web: "https://www.zeptonow.com", said: ["zepto"] },
  { name: "Google Pay", pkg: "com.google.android.apps.nbu.paisa.user", deep: "tez://upi/", web: "", said: ["gpay", "google pay", "g pay"] },
  { name: "PhonePe", pkg: "com.phonepe.app", deep: "phonepe://", web: "", said: ["phonepe", "phone pe"] },
  { name: "Paytm", pkg: "net.one97.paytm", deep: "paytmmp://", web: "https://paytm.com", said: ["paytm"] },
  { name: "Uber", pkg: "com.ubercab", deep: "uber://", web: "https://m.uber.com", said: ["uber"] },
  { name: "Ola", pkg: "com.olacabs.customer", deep: "olacabs://app/launch", web: "https://book.olacabs.com", said: ["ola"] },
  { name: "Rapido", pkg: "com.rapido.passenger", web: "https://www.rapido.bike", said: ["rapido"] },
  { name: "IRCTC", pkg: "cris.org.in.prs.ima", web: "https://www.irctc.co.in", said: ["irctc"] },
  { name: "Cricbuzz", pkg: "com.cricbuzz.android", web: "https://www.cricbuzz.com", said: ["cricbuzz"] },
  { name: "Truecaller", pkg: "com.truecaller", web: "", said: ["truecaller"] },
  { name: "Play Store", pkg: "com.android.vending", deep: "market://search?q=", web: "https://play.google.com", said: ["play store", "playstore", "google play"] },
];

/** The app someone means by "calculator", "whats app", "insta"... or null. */
export function findApp(said) {
  const s = String(said || "").toLowerCase().replace(/\s+app$/, "").replace(/[^\p{L}\p{N} ]/gu, "").trim();
  return APPS.find((a) => a.said.includes(s)) || null;
}

/** A deep-link intent: opens the app at `deep` (e.g. whatsapp://send), or `fallback` if it isn't installed. */
export function deepIntent(deep, pkg, fallback) {
  const [, scheme, rest] = deep.match(/^([\w.+-]+):(?:\/\/)?(.*)$/) || [];
  return `intent://${rest}#Intent;scheme=${scheme};package=${pkg};S.browser_fallback_url=${enc(fallback)};end`;
}

/**
 * The link that opens an app, or null.
 *   Saathi app: the app's home screen (the native side opens any launcher app).
 *   Chrome on Android: only deep links (custom schemes) or plain tel:/sms:/geo: work. Otherwise the website,
 *     which Android often hands to the installed app. Calculator, camera etc. need the Saathi app.
 *   Computer: the website.
 */
export function appUrl(app = {}, plat = platform(), ua) {
  const a = { ...(APPS.find((x) => x.pkg && x.pkg === app.pkg) || {}), ...app };
  const store = a.pkg ? `https://play.google.com/store/apps/details?id=${a.pkg}` : "";
  if (plat === "android" && a.pkg) return launchIntent(a.pkg, a.web || store);
  if (plat === "mobile-web" && isAndroid(ua)) {
    if (a.plain) return a.plain;
    if (a.deep && a.pkg) return deepIntent(a.deep, a.pkg, a.web || store);
    return a.web || null;
  }
  return a.web || null;
}
