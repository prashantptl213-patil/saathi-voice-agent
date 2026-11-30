// The card for a hand-off: call, message, email, directions, ride, UPI, calendar, copy / share.
// Nothing opens on its own: every app is one tap away. Missing numbers / UPI ids are asked once and kept on
// this device (actions/contacts.js).
import * as contacts from "../actions/contacts.js";
import { missing, resolve, rupees, who, whenText } from "../actions/device.js";
import { RIDE_APPS, isEmail, isVpa, phoneNumber } from "../actions/handoff.js";
import { qrSvg } from "../actions/qr.js";
import { h } from "../core/dom.js";
import * as android from "../features/android.js";
import { toast } from "../core/toast.js";
import { canShare, copyText, downloadIcs, shareText } from "../features/share.js";

const HEAD = {
  call: (i) => ["📞", `Call ${who(i)}`, i.params.phone || "Number not saved yet"],
  sms: (i) => ["💬", `SMS to ${who(i)}`, i.params.body ? `“${i.params.body}”` : i.params.phone],
  whatsapp: (i) => ["💬", `WhatsApp to ${who(i)}`, i.params.body ? `“${i.params.body}”` : i.params.phone],
  email: (i) => ["✉️", `Email to ${who(i)}`, [i.params.subject, i.params.body].filter(Boolean).join(" · ") || i.params.to],
  navigate: (i) => ["🧭", `Directions to ${i.target}`, "Google Maps"],
  ride: (i) => ["🚕", i.params.destination ? `Ride to ${i.params.destination}` : "Book a ride", RIDE_APPS[i.params.app]?.name || "Uber · Ola · Rapido"],
  pay: (i) => ["₹", `Pay ${i.params.amount ? rupees(i.params.amount) + " " : ""}to ${who(i)}`,
    [i.params.vpa, i.params.note].filter(Boolean).join(" · ") || "UPI"],
  "calendar.add": (i) => ["📅", i.target, whenText(i.params)],
  "app.open": (i) => ["📱", `Open ${i.target}`, i.platform === "desktop" ? (i.url ? "On the web" : "A phone app")
    : i.url || i.platform === "android" ? "App" : "Opens from the Saathi Android app"],
  copy: () => ["📋", "Copy the reply", ""],
  share: () => ["🔗", "Share the reply", ""],
};

// a link button: http(s) in a new tab; tel:, upi:, intent: etc. in place (the OS hands them to the app)
function go(label, url, { primary = true, onclick } = {}) {
  const web = /^https?:/i.test(url);
  return h("a", { class: `btn small${primary ? " primary" : ""}`, href: url, target: web ? "_blank" : null,
    rel: web ? "noopener noreferrer" : null, text: label, onclick });
}
const btn = (label, onclick, primary = false) => h("button", { type: "button", class: `btn small${primary ? " primary" : ""}`, text: label, onclick });

async function copy(text, what = "Copied") {
  toast(await copyText(text) ? what : "Couldn't copy here", { type: "info", timeout: 2500 });
}

/** The previous assistant reply in the chat (for "copy that" / "share this"). */
function previousReply(card) {
  let m = card.closest(".msg")?.previousElementSibling;
  while (m && !m.classList.contains("assistant")) m = m.previousElementSibling;
  return m?.querySelector(".md")?.innerText.trim() || "";
}

// ---- asking once for a number / email / UPI id
const ASK = {
  phone: { type: "tel", placeholder: "Mobile number", valid: (v) => !!phoneNumber(v), norm: phoneNumber, bad: "That doesn't look like a phone number" },
  email: { type: "email", placeholder: "Email address", valid: isEmail, norm: (v) => v.trim(), bad: "That doesn't look like an email address" },
  vpa: { type: "text", placeholder: "UPI ID, e.g. name@okaxis", valid: isVpa, norm: (v) => v.trim(), bad: "A UPI ID looks like name@bank" },
};

function askForm(i, field, redraw) {
  const a = ASK[field];
  const input = h("input", { type: a.type, placeholder: a.placeholder, "aria-label": a.placeholder, autocomplete: "off", inputmode: field === "phone" ? "tel" : null });
  return h("form", { class: "dc-ask", onsubmit: (e) => {
    e.preventDefault();
    if (!a.valid(input.value)) { toast(a.bad, { type: "error" }); input.focus(); return; }
    contacts.save(i.target, { [field]: a.norm(input.value) });
    toast(`Saved ${who(i)} on this device`, { timeout: 2500 });
    redraw();
  } }, input, h("button", { type: "submit", class: "btn small primary", text: "Save" }),
  h("small", { class: "hint", text: "Kept on this device only." }));
}

function actions(i, card) {
  const p = i.params;
  switch (i.action) {
    case "call": return [go("Call", i.url), btn("Copy number", () => copy(p.phone))];
    case "sms": return [go("Send", i.url), p.body && btn("Copy text", () => copy(p.body))];
    case "whatsapp": return [go(p.phone ? "Send" : "Pick in WhatsApp", i.url), p.body && btn("Copy text", () => copy(p.body))];
    case "email": return [go("Open email", i.url), p.body && btn("Copy text", () => copy(p.body))];
    case "navigate": return [go("Start", i.url), canShare() ? btn("Share", () => shareText({ title: i.target, url: i.fallbackUrl }))
      : btn("Copy link", () => copy(i.fallbackUrl, "Link copied"))];
    case "ride": {
      const apps = p.app ? [p.app] : ["uber", "ola", "rapido"];
      return apps.map((a, n) => go(p.app ? `Open ${RIDE_APPS[a].name}` : RIDE_APPS[a].name, resolve({ ...i, params: { ...p, app: a } }).url, {
        primary: n === 0,
        // only Uber's link takes the drop-off: copy it for the others
        onclick: a !== "uber" && p.destination ? () => copy(p.destination, `“${p.destination}” copied, paste it in ${RIDE_APPS[a].name}`) : null,
      }));
    }
    case "pay": return i.platform === "desktop" ? [btn("Copy UPI link", () => copy(i.url, "UPI link copied"))]
      : [go(p.amount ? `Pay ${rupees(p.amount)}` : "Pay", i.url), btn("Copy UPI ID", () => copy(p.vpa))];
    case "calendar.add": {
      const ev = { title: i.target, start: new Date(p.start), end: new Date(p.end), allDay: !!p.allDay };
      return [btn("Add to calendar", () => downloadIcs(ev), true), go("Google Calendar", i.fallbackUrl, { primary: false })];
    }
    case "app.open":
      if (android.inApp) return [btn("Open", () => android.openApp({ ...p, name: i.target }) || toast(`${i.target} isn't on this phone`, { type: "error" }), true)];
      return i.url ? [go("Open", i.url)] : [];
    case "copy": return [btn("Copy", () => copy(previousReply(card)), true)];
    case "share": return [btn(canShare() ? "Share" : "Copy", () => shareText({ text: previousReply(card) }).then((r) => {
      if (r === "copied") toast("Copied: paste it anywhere", { timeout: 2500 });
    }), true)];
    default: return [];
  }
}

export function deviceCard(c) {
  const card = h("div", { class: "card device-card" });
  const draw = () => {
    const i = resolve(c.intent);
    const [emoji, title, sub] = (HEAD[i.action] || (() => ["📲", i.action, ""]))(i);
    const need = missing(i);
    const parts = [h("div", { class: "dc-head" }, h("span", { class: "dc-icon", "aria-hidden": "true", text: emoji }),
      h("div", { class: "dc-main" }, h("b", { text: title }), sub ? h("small", { text: sub }) : null))];
    if (need) parts.push(askForm(i, need, draw));
    if (i.action === "pay" && i.url && i.platform === "desktop") {
      const box = h("div", { class: "dc-qr" }, h("small", { class: "hint", text: "Making the QR code…" }));
      qrSvg(i.url, { label: `UPI QR code to pay ${who(i)}` }).then((svg) => box.replaceChildren(svg ||
        h("small", { class: "hint", text: "QR code isn't available offline. Use Copy UPI link." })));
      parts.push(box);
    }
    if (i.action === "pay") parts.push(h("p", { class: "dc-note", text: "Saathi can't see whether a payment went through. Check your UPI app." }));
    if (!need || i.action === "whatsapp") parts.push(h("div", { class: "dc-actions" }, ...actions(i, card).filter(Boolean)));
    if (need === null && ["call", "sms", "whatsapp", "email", "pay"].includes(i.action) && contacts.get(i.target) && !saidDirectly(i)) {
      parts.push(h("button", { type: "button", class: "linkish dc-forget", text: `Change ${who(i)}'s details`,
        onclick: () => { contacts.remove(i.target); draw(); } }));
    }
    card.replaceChildren(...parts);
  };
  draw();
  return card;
}

// the number / UPI id came from what you said (not from saved contacts): nothing to change
function saidDirectly(i) {
  const said = String(i.target || "");
  return !!(phoneNumber(said) || isVpa(said) || isEmail(said));
}
