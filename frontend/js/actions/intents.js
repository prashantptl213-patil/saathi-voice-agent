// Local intent parser: common English / Hinglish commands -> action objects, with no model and no network.
//
//   parse("10 min ka timer lagao") -> { action: "timer.start", target: null, params: { seconds: 600, label: "" }, ... }
//   parse("Pay ₹200 to Rahul")     -> { action: "pay", target: "Rahul", params: { amount: 200, ... }, status: "needs_input" }
//   parse("what's the weather")    -> null   (not ours: a normal Saathi turn answers it)
//
// Every result is { action, target, params, fallbackUrl, status }:
//   status "ready"        everything needed is there
//          "needs_input"  a contact's number, email or UPI id is missing (the card asks for it once)
// Hand-offs only build links (handoff.js). The card opens them when you tap; nothing is dialled or paid on its own.
// Pure: no DOM. Tests: tests/js/intents.test.mjs with the shared cases in tests/fixtures/intents.json.
import * as link from "./handoff.js";

/** Actions that hand off to another app or the system (the rest are Saathi's own: timers, lists, notes...). */
export const DEVICE = new Set(["call", "sms", "whatsapp", "email", "navigate", "ride", "pay", "calendar.add", "copy", "share",
  "app.open"]);

const result = (action, target, params = {}, fallbackUrl = null, status = "ready") => ({ action, target, params, fallbackUrl, status });

// ------------------------------------------------------------------ cleaning
const FILLER_HEAD = /^(?:(?:hey|hi|ok|okay)\s+)?(?:saathi|sathi)[,!.]?\s+|^(?:please|pls|plz|zara|jara|jaldi)\s+/i;
const FILLER_TAIL = /\s+(?:please|pls|plz|na|yaar|ji|now)$/i;

export function clean(text) {
  let t = String(text || "").normalize("NFC").replace(/\s+/g, " ").trim().replace(/[\s.!?।]+$/u, "");
  for (let i = 0; i < 3; i++) t = t.replace(FILLER_HEAD, "").replace(FILLER_TAIL, "").replace(/[\s,.!?।]+$/u, "");
  return t;
}

const person = (s) => String(s || "").trim().replace(/^(?:to|my|meri|mere|mera|apni|apne)\s+/i, "").replace(/[,:]$/, "").trim();
const titleCase = (s) => s.replace(/(^|\s)(\p{L})/gu, (_, a, b) => a + b.toUpperCase());

// ------------------------------------------------------------------ durations ("10 min", "dedh ghanta")
const NUM = { a: 1, an: 1, one: 1, ek: 1, two: 2, do: 2, three: 3, teen: 3, four: 4, char: 4, chaar: 4, five: 5, paanch: 5,
  panch: 5, six: 6, chhe: 6, seven: 7, saat: 7, eight: 8, aath: 8, nine: 9, nau: 9, ten: 10, das: 10, fifteen: 15,
  pandrah: 15, twenty: 20, bees: 20, thirty: 30, tees: 30, forty: 40, chalis: 40, fifty: 50, pachas: 50 };
const UNIT = [[/^(?:s|sec|secs|seconds?|सेकंड)$/i, 1], [/^(?:m|min|mins|minutes?|minat|minit|मिनट)$/i, 60],
  [/^(?:h|hr|hrs|hours?|ghanta|ghante|घंटा|घंटे)$/i, 3600]];
const DUR = new RegExp(`(\\d+(?:\\.\\d+)?|${Object.keys(NUM).sort((a, b) => b.length - a.length).join("|")})\\s*-?\\s*` +
  "(seconds?|secs?|sec|s|minutes?|mins?|min|m|minat|minit|hours?|hrs?|hr|h|ghanta|ghante|सेकंड|मिनट|घंटा|घंटे)(?=[^\\p{L}]|$)", "giu");

export function duration(t) {
  let s = 0;
  if (/\b(half an hour|aadha ghanta|adha ghanta)\b/i.test(t)) s += 1800;
  if (/\bdedh ghant[ae]\b/i.test(t)) s += 5400;
  if (/\bdhai ghant[ae]\b/i.test(t)) s += 9000;
  for (const m of t.matchAll(DUR)) {
    const n = /\d/.test(m[1]) ? parseFloat(m[1]) : NUM[m[1].toLowerCase()];
    const unit = UNIT.find(([re]) => re.test(m[2]));
    if (n && unit) s += n * unit[1];
  }
  return Math.round(s);
}

// ------------------------------------------------------------------ dates and times for calendar events
const DAYS = ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"];
const MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"];

/** Pull "tomorrow at 5 pm" / "kal shaam 6 baje" / "on 3 dec" out of text. Returns { start, end, allDay, rest } or null. */
export function when(text, now = new Date()) {
  let rest = ` ${text} `;
  const take = (re) => { const m = rest.match(re); if (m) rest = rest.replace(m[0], " "); return m; };
  const day = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  let dated = false, timed = false, h = 0, min = 0;

  if (take(/\s(?:on\s+)?(?:the\s+)?(?:day after tomorrow|parso|parson)\s/i)) { day.setDate(day.getDate() + 2); dated = true; }
  else if (take(/\s(?:tomorrow|tmrw|tmr|kal)\s/i)) { day.setDate(day.getDate() + 1); dated = true; }
  else if (take(/\s(?:today|aaj|tonight)\s/i)) dated = true;
  else {
    let m = take(new RegExp(`\\s(?:on\\s+|this\\s+|next\\s+)?(${DAYS.join("|")}|${DAYS.map((d) => d.slice(0, 3)).join("|")})\\s`, "i"));
    if (m) {
      const want = DAYS.findIndex((d) => d.startsWith(m[1].toLowerCase().slice(0, 3)));
      day.setDate(day.getDate() + (((want - day.getDay() + 7) % 7) || 7));
      dated = true;
    } else if ((m = take(new RegExp(`\\s(?:on\\s+)?(\\d{1,2})(?:st|nd|rd|th)?\\s+(${MONTHS.join("|")})[a-z]*\\s`, "i")))
      || (m = take(new RegExp(`\\s(?:on\\s+)?(${MONTHS.join("|")})[a-z]*\\s+(\\d{1,2})(?:st|nd|rd|th)?\\s`, "i")))) {
      const [d, mon] = /\d/.test(m[1]) ? [m[1], m[2]] : [m[2], m[1]];
      day.setMonth(MONTHS.indexOf(mon.toLowerCase().slice(0, 3)), Number(d));
      if (day < new Date(now.getFullYear(), now.getMonth(), now.getDate())) day.setFullYear(day.getFullYear() + 1);
      dated = true;
    }
  }

  const period = take(/\s(subah|morning|dopahar|afternoon|shaam|sham|evening|raat|night)\s(?=.*\d)/i)?.[1]?.toLowerCase() || "";
  let m = take(/\s(?:at\s+|@\s*)?(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)\s/i);
  if (m) {
    h = Number(m[1]) % 12 + (/^p/i.test(m[3]) ? 12 : 0); min = Number(m[2] || 0); timed = true;
  } else if ((m = take(/\s(?:at\s+)?(\d{1,2})(?:[:.](\d{2}))?\s*baje\s/i)) || (m = take(/\s(?:at|@)\s*(\d{1,2})(?:[:.](\d{2}))?\s/i))
    || (m = take(/\s(\d{1,2})[:.](\d{2})\s/))) {
    h = Number(m[1]); min = Number(m[2] || 0); timed = true;
    const pm = /dopahar|afternoon|shaam|sham|evening|raat|night/.test(period) || (!period && h >= 1 && h <= 7);
    if (pm && h < 12) h += 12;
  }
  if (!dated && !timed) return null;
  if (timed && (h > 23 || min > 59)) return null;
  const start = new Date(day);
  if (timed) {
    start.setHours(h, min, 0, 0);
    if (!dated && start <= now) start.setDate(start.getDate() + 1);   // "at 9 am" said in the evening = tomorrow
  }
  const end = new Date(start);
  if (timed) end.setHours(end.getHours() + 1); else end.setDate(end.getDate() + 1);
  rest = rest.replace(/\s+(?:on|at|for|ko|ke|ka)\s*$/i, " ").replace(/\s+/g, " ").trim();
  return { start, end, allDay: !timed, rest };
}

// ------------------------------------------------------------------ the patterns, most specific first
const RIDE = "uber|ola|rapido|cab|taxi|auto rickshaw|auto|bike taxi|bike";
const RUPEE = String.raw`(?:₹|rs\.?|inr|rupees?|rupaye|rupaiye|rupay|\/-)`;
const AMT = String.raw`${RUPEE}?\s?(\d[\d,]*(?:\.\d{1,2})?)\s?(k)?\s?${RUPEE}?`;
const MSG = "whatsapp message|whatsapp|wa|sms|text message|text|message|msg";
const PANELS = { note: "personal", notes: "personal", list: "personal", lists: "personal", timer: "timers", timers: "timers",
  reminder: "timers", reminders: "timers", docs: "docs", documents: "docs", files: "docs", settings: "settings", preferences: "settings" };
const PANEL_WORDS = Object.keys(PANELS).join("|");
const DO = String.raw`(?:\s*(?:karo|kar do|kar lo|do|dena|lo))?`;

function amount(num, k) {
  const n = parseFloat(String(num).replace(/,/g, "")) * (k ? 1000 : 1);
  return Number.isFinite(n) && n > 0 ? n : null;
}

/** Split "Rahul I'm running late" into a name and the message, using saved contact names when they match. */
function nameAndBody(rest, names = []) {
  rest = rest.trim();
  let m = rest.match(/^(.+?)(?:\s*[,:]\s*|\s+(?:saying|that|to say|ki|ke)\s+)(.*)$/i);
  if (m && m[1].split(" ").length <= 3) return [person(m[1]), m[2]];
  if ((m = rest.match(/^(\+?[\d\s-]{6,16}\d)(?:\s+(.*))?$/))) return [m[1].trim(), m[2] || ""];
  const low = rest.toLowerCase().replace(/^(?:my|to)\s+/, "");
  const known = names.map((n) => n.toLowerCase()).filter((n) => low === n || low.startsWith(n + " ")).sort((a, b) => b.length - a.length)[0];
  const words = rest.replace(/^(?:my|to)\s+/i, "").split(" ");
  const k = known ? known.split(" ").length : 1;
  return [words.slice(0, k).join(" "), words.slice(k).join(" ")];
}

function contact(name, opts, field) {
  const c = opts.contacts?.get?.(name);
  return (c && c[field]) || "";
}

function callIntent(target, opts) {
  if (/^(?:me|it|this|that|off)\b/i.test(target)) return null;
  const phone = link.phoneNumber(target) || contact(target, opts, "phone");
  return result("call", target, { phone }, phone ? link.telUrl(phone) : null, phone ? "ready" : "needs_input");
}

function messageIntent(kind, target, body, opts) {
  if (!target || /^(?:me|myself)$/i.test(target)) return null;
  const phone = link.phoneNumber(target) || contact(target, opts, "phone");
  const wa = /whatsapp|^wa$/i.test(kind);
  const url = wa ? link.whatsappUrl(phone, body) : phone ? link.smsUrl(phone, body, opts.ua) : null;
  return result(wa ? "whatsapp" : "sms", target, { phone, body: body.trim() }, url, phone ? "ready" : "needs_input");
}

function emailIntent(target, subject, body, opts) {
  const to = link.isEmail(target) ? target : contact(target, opts, "email");
  return result("email", target, { to, subject: (subject || "").trim(), body: (body || "").trim() },
    link.mailUrl(to, subject, body), to ? "ready" : "needs_input");
}

function payIntent(target, amt, note, opts) {
  target = person(target);
  if (!target || target.split(" ").length > 4) return null;
  const vpa = link.isVpa(target) ? target : contact(target, opts, "vpa");
  const name = link.isVpa(target) ? "" : titleCase(target);
  return result("pay", target, { vpa, name, amount: amt, note: (note || "").trim() },
    vpa ? link.upiUrl({ vpa, name, amount: amt, note }) : null, vpa ? "ready" : "needs_input");
}

function rideIntent(app, dest, opts) {
  const a = /uber/i.test(app) ? "uber" : /ola/i.test(app) ? "ola" : /rapido|bike/i.test(app) ? "rapido" : null;
  dest = (dest || "").trim();
  return result("ride", dest || null, { app: a, destination: dest }, link.rideUrl(a || "uber", dest, opts.platform, opts.ua));
}

function navigateIntent(dest, opts) {
  dest = (dest || "").replace(/^(?:mujhe|hume|humein)\s+/i, "").trim();
  if (!dest || dest.split(" ").length > 8) return null;
  return result("navigate", dest, { url: link.mapsUrl(dest, opts.platform, opts.ua) }, link.mapsWebUrl(dest));
}

function calendarIntent(text, opts) {
  const w = when(text, opts.now || new Date());
  if (!w) return null;
  const title = titleCase(w.rest.replace(/^(?:an?|the)\s+/i, "")) || "Event";
  return result("calendar.add", title, { start: w.start.toISOString(), end: w.end.toISOString(), allDay: w.allDay },
    link.googleCalendarUrl({ title, start: w.start, end: w.end, allDay: w.allDay }));
}

const RULES = [
  // ---- Saathi's own controls
  (t) => (t.split(" ").length <= 8 && /\b(?:cancel|stop|band|hatao|delete|remove|clear)\b.*\btimers?\b|\btimers?\b.*\b(?:cancel|band|hatao|stop|delete|remove)\b/i.test(t)
    ? result("timer.cancel", null) : null),
  (t) => {
    if (!/\btimer\b|टाइमर/i.test(t)) return null;
    const seconds = duration(t);
    if (!(seconds >= 1 && seconds <= 6 * 3600)) return null;
    let label = (t.match(/\bfor (?:the |my )?([a-z][a-z ]{1,20})$/i) || [])[1] || "";
    if (label && duration(label)) label = "";
    if (!label) {
      const before = (t.match(/(\p{L}+)\s+timer\b/iu) || [])[1] || "";
      if (before && !/^(?:a|an|the|ka|ki|minutes?|mins?|min|seconds?|secs?|hours?|hrs?|ghant[ae]|set|start|ek|minat)$/i.test(before) && !NUM[before.toLowerCase()]) label = before;
    }
    return result("timer.start", null, { seconds, label: label.trim().toLowerCase() });
  },
  // ---- rides (before "call", so "call a cab" books a ride)
  (t, o) => {
    let m = t.match(new RegExp(`^(?:book|get|call|order|find)(?: me)?(?: an?| the)? (${RIDE})(?: ride| cab| taxi)?(?: (?:to|for|till|upto|towards) (.+))?$`, "i"))
      || t.match(new RegExp(`^(uber|ola|rapido)(?: ride)? (?:to|for) (.+)$`, "i"));
    if (m) return rideIntent(m[1], m[2], o);
    m = t.match(new RegExp(`^(.+?) (?:ke liye|tak|jaane ke liye|jane ke liye) (?:ek |an? )?(${RIDE})(?: ride)?(?: book)?(?:\\s*(?:karo|kar do|bulao|bula do|mangao|chahiye))?$`, "i"));
    return m ? rideIntent(m[2], m[1].replace(/^(?:mujhe|hume)\s+/i, ""), o) : null;
  },
  // ---- UPI payments
  (t, o) => {
    let m = t.match(new RegExp(`^(?:pay|send|transfer|give)\\s+${AMT}\\s+to\\s+(.+?)(?:\\s+for\\s+(.+))?$`, "i"));
    if (m) return payIntent(m[3], amount(m[1], m[2]), m[4], o);
    m = t.match(new RegExp(`^pay\\s+(?:to\\s+)?(.+?)\\s+${AMT}(?:\\s+for\\s+(.+))?$`, "i"));
    if (m && !/\d/.test(m[1])) return payIntent(m[1], amount(m[2], m[3]), m[4], o);
    m = t.match(new RegExp(`^(.+?)\\s+ko\\s+${AMT}\\s+(?:bhejo|bhej do|de do|dedo|pay karo|pay kar do|transfer karo|transfer kar do|send karo|send kar do)$`, "i"));
    if (m) return payIntent(m[1], amount(m[2], m[3]), "", o);
    m = t.match(/^pay\s+(?:to\s+)?(\S+@\S+|.+?)(?:\s+for\s+(.+))?$/i);   // no amount: only for a UPI id or a saved contact
    if (m && (link.isVpa(m[1]) || contact(person(m[1]), o, "vpa"))) return payIntent(m[1], null, m[2], o);
    return null;
  },
  // ---- calls
  (t, o) => {
    const m = t.match(/^(?:call|phone|dial|ring)(?:\s+up)?\s+(.+?)(?:\s+(?:now|on (?:his|her|their|the) (?:phone|mobile)|on mobile))?$/i)
      || t.match(/^(.+?)\s+ko\s+(?:call|phone|fone|phone call|ring)(?:\s*(?:karo|kar do|lagao|laga do|milao|mila do|karna|kar))?$/i)
      || t.match(/^(.+?)\s+(?:ka|ki|ke)\s+(?:number|phone)\s+(?:milao|lagao|dial karo)$/i);
    return m && m[1].split(" ").length <= 4 ? callIntent(person(m[1]), o) : null;
  },
  // ---- SMS / WhatsApp
  (t, o) => {
    let m = t.match(new RegExp(`^(.+?)\\s+ko\\s+(${MSG})(?:\\s+(?:pe|par|pr))?(?:\\s+(?:message|msg))?(?:\\s*(?:karo|kar do|bhejo|bhej do|send karo|likho|bolo|batao))?(?:\\s+(?:ki|ke|that|saying)\\s+(.+))?$`, "i"));
    if (m && m[1].split(" ").length <= 3) return messageIntent(m[2], person(m[1]), m[3] || "", o);
    m = t.match(new RegExp(`^(?:send\\s+(?:an?\\s+)?)?(${MSG})(?:\\s+message)?\\s+(?:to\\s+)?(.+)$`, "i"));
    if (!m || /^(?:kholo|khol do|kholna|open(?: karo| kar do)?|chalu karo|start karo|chalao|app)$/i.test(m[2])) return null;   // "WhatsApp kholo" opens the app
    const [name, body] = nameAndBody(m[2], o.contacts?.names || []);
    return messageIntent(m[1], person(name), body, o);
  },
  // ---- email
  (t, o) => {
    let m = t.match(/^(?:send\s+(?:an?\s+)?)?(?:email|e-mail|mail)\s+(?:to\s+)?(\S+@\S+|\S+(?:\s\S+)?)(?:\s+(?:about|regarding|re|subject)\s+(.+?))?(?:(?:\s*[,:]\s*|\s+saying\s+|\s+that\s+)(.+))?$/i);
    if (m) return emailIntent(person(m[1]), m[2], m[3], o);
    m = t.match(/^(.+?)\s+ko\s+(?:email|e-mail|mail)(?:\s*(?:karo|kar do|bhejo|bhej do))?(?:\s+(?:ki|that)\s+(.+))?$/i);
    return m && m[1].split(" ").length <= 3 ? emailIntent(person(m[1]), "", m[2], o) : null;
  },
  // ---- maps
  (t, o) => {
    const m = t.match(/^(?:navigate|navigation|directions?|get directions|route|drive|take me|show (?:me )?(?:the )?(?:way|route|directions)|how (?:do i|can i|to) (?:get|go|reach))(?:\s+me)?\s+(?:to|for|till|towards)\s+(.+)$/i)
      || t.match(/^navigate\s+(.+)$/i)
      || t.match(/^(.+?)\s+(?:ka|ki|ke liye|tak ka|jaane ka|jane ka)\s+(?:rasta|raasta|route|directions?|map)(?:\s*(?:dikhao|batao|bata do|dikha do|kholo))?$/i)
      || t.match(/^(.+?)\s+(?:tak\s+)?le\s+chal(?:o)?$/i);
    return m ? navigateIntent(m[1], o) : null;
  },
  // ---- calendar
  (t, o) => {
    const m = t.match(/^(?:add|put|create|schedule|set up|make)\s+(?:an?\s+)?(?:event\s+)?(.+?)\s+(?:to|in|on|into)\s+(?:my\s+|the\s+)?(?:google\s+)?calendar$/i)
      || t.match(/^(?:calendar|cal)\s+(?:me|mein|par|pe)\s+(.+?)\s+(?:add|daal|daalo|dalo|likho|jodo)(?:\s*(?:karo|kar do|do))?$/i)
      || t.match(/^(?:schedule|set up)\s+(?:an?\s+)?((?:meeting|call|appointment|event)\b.+)$/i);
    return m ? calendarIntent(m[1], o) : null;
  },
  // ---- lists and notes
  (t) => {
    const m = t.match(/^(?:add|put|include)\s+(.+?)\s+(?:to|in|on|into)\s+(?:my\s+|the\s+)?(.+?)\s+list$/i);
    if (m) return listIntent(m[2], m[1]);
    const h = t.match(new RegExp(`^(?:my\\s+|meri\\s+|mere\\s+)?(\\S+)\\s+list\\s+(?:me|mein|mai|main|par|pe)\\s+(.+?)\\s+(?:add|daal|dal|daalo|dalo|likho|likh|jodo)${DO}$`, "i"))
      || null;
    if (h) return listIntent(h[1], h[2]);
    const h2 = t.match(new RegExp(`^(.+?)\\s+(?:ko\\s+)?(?:my\\s+|meri\\s+|mere\\s+)?(\\S+)\\s+list\\s+(?:me|mein|mai|main|par|pe)\\s+(?:add|daal|dal|daalo|dalo|likho|likh|jodo)${DO}$`, "i"));
    return h2 ? listIntent(h2[2], h2[1]) : null;
  },
  (t) => {
    const m = t.match(/^(?:take|make|add|write|create|save)\s+(?:a\s+)?note(?:\s+(?:that|saying|to|of|about))?\s*:?\s+(.+)$/i)
      || t.match(/^note(?:\s+down|\s+that)?\s*:?\s+(?!karo\b|kar\b)(.+)$/i)
      || t.match(/^note\s+(?:karo|kar lo|kar do|likho)(?:\s+ki)?\s+(.+)$/i)
      || t.match(/^(.+?)\s+(?:note|likh)\s+(?:karo|kar lo|kar do|lo)$/i);
    return m ? result("note.add", null, { text: m[1].trim() }) : null;
  },
  // ---- panels, theme
  (t) => {
    const m = t.match(new RegExp(`^(?:open|show|go to|show me)\\s+(?:my\\s+|the\\s+)?(${PANEL_WORDS})(?:\\s+(?:panel|page|tab))?$`, "i"))
      || t.match(new RegExp(`^(?:my\\s+|meri\\s+|mere\\s+)?(${PANEL_WORDS})\\s+(?:kholo|khol do|dikhao|dikha do|open karo|open kar do)$`, "i"));
    return m ? result("panel.open", PANELS[m[1].toLowerCase()]) : null;
  },
  (t) => {
    const m = t.match(/^(?:switch to|turn on|enable|use|set|change to)?\s*(dark|light|night)\s+(?:mode|theme)(?:\s+on)?(?:\s*(?:karo|kar do|lagao|laga do|chalu karo|on karo))?$/i);
    return m ? result("theme.set", /light/i.test(m[1]) ? "light" : "dark") : null;
  },
  // ---- phone apps ("open calculator", "WhatsApp kholo", "open Swiggy app"). Unknown names only with the word "app".
  (t) => {
    const m = t.match(/^(?:open|launch|start|run)\s+(?:the\s+|my\s+)?(.+?)$/i)
      || t.match(/^(?:my\s+|mera\s+|meri\s+)?(.+?)\s+(?:kholo|khol do|kholna|open karo|open kar do|chalu karo|start karo|chalao)$/i);
    if (!m) return null;
    const said = m[1].trim(), app = link.findApp(said);
    const named = said.match(/^(.+?)\s+app$/i);
    if (!app && !named) return null;
    const name = app ? app.name : titleCase(named[1]);
    return result("app.open", name, { key: app?.key || null, pkg: app?.pkg || "", web: app?.web || "" }, app?.web || null);
  },
  // ---- the last reply
  (t) => {
    const m = t.match(/^(copy|share)(?:\s+(?:that|this|it|the\s+(?:last\s+|previous\s+)?(?:reply|answer|message|response)))?$/i)
      || t.match(/^(?:ise|isko|ye|yeh)\s+(copy|share)\s+(?:karo|kar do)$/i);
    return m ? result(m[1].toLowerCase(), "last_reply") : null;
  },
];

function listIntent(name, itemsText) {
  const items = itemsText.split(/\s*(?:,|\band\b|\baur\b|&|\+)\s*/i).map((s) => s.replace(/^(?:some|a|an|ko)\s+|\s+ko$/gi, "").trim()).filter(Boolean);
  name = name.replace(/^(?:my|the|meri|mere)\s+/i, "").trim().toLowerCase();
  return items.length ? result("list.add", name, { items }) : null;
}

/**
 * opts: { contacts: { get(name) -> {phone, email, vpa} | null, names: [saved names] }, platform, ua, now }
 * Returns an action object or null.
 */
export function parse(text, opts = {}) {
  const t = clean(text);
  if (!t || t.split(" ").length > 40) return null;
  for (const rule of RULES) {
    const r = rule(t, opts);
    if (r) return r;
  }
  return null;
}
