// A parsed hand-off (intents.js) made ready for this device: saved contact details filled in, the right link for
// a phone or a computer, and the short reply Saathi says out loud.
import * as contacts from "./contacts.js";
import * as link from "./handoff.js";

const titleCase = (s) => String(s || "").replace(/(^|\s)(\p{L})/gu, (_, a, b) => a + b.toUpperCase());
export const who = (i) => (/[@\d]/.test(i.target || "") ? i.target : titleCase(i.target || ""));   // UPI ids, numbers as said
export const rupees = (n) => `₹${Number(n).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;

/** Which detail a card has to ask for ("phone" | "email" | "vpa"), or null. */
export function missing(i) {
  const p = i.params || {};
  if (["call", "sms", "whatsapp"].includes(i.action) && !p.phone) return "phone";
  if (i.action === "email" && !p.to) return "email";
  if (i.action === "pay" && !p.vpa) return "vpa";
  return null;
}

/** A copy of the intent with saved contact details and `url` (the link for this device) filled in. */
export function resolve(intent, plat = link.platform(), ua = navigator.userAgent) {
  const i = JSON.parse(JSON.stringify(intent || {}));
  const p = (i.params ||= {});
  const saved = i.target ? contacts.get(i.target) : null;
  switch (i.action) {
    case "call": p.phone ||= saved?.phone || ""; i.url = p.phone ? link.telUrl(p.phone) : null; break;
    case "sms": p.phone ||= saved?.phone || ""; i.url = p.phone ? link.smsUrl(p.phone, p.body, ua) : null; break;
    case "whatsapp": p.phone ||= saved?.phone || ""; i.url = link.whatsappUrl(p.phone, p.body); break;
    case "email": p.to ||= saved?.email || ""; i.url = link.mailUrl(p.to, p.subject, p.body); break;
    case "pay":
      p.vpa ||= saved?.vpa || "";
      i.url = p.vpa ? link.upiUrl({ vpa: p.vpa, name: p.name, amount: p.amount, note: p.note }) : null;
      break;
    case "navigate": i.url = link.mapsUrl(i.target, plat, ua); break;
    case "ride": i.url = link.rideUrl(p.app || "uber", p.destination, plat, ua); break;
    case "app.open": i.url = link.appUrl(p, plat, ua); break;
    default: i.url = i.fallbackUrl || null;
  }
  i.status = missing(i) ? "needs_input" : "ready";
  i.platform = plat;
  return i;
}

function whenText(p) {
  const s = new Date(p.start);
  const day = s.toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" });
  return p.allDay ? day : `${day}, ${s.toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}`;
}
export { whenText };

const RIDE_NAME = { uber: "Uber", ola: "Ola", rapido: "Rapido" };

/** What Saathi says (our own TTS speaks it). lang "hi" -> Hindi in Devanagari. */
export function reply(i, lang = "en", { copied = false, opened = null } = {}) {
  const hi = lang === "hi", name = who(i), p = i.params || {}, need = missing(i);
  const ask = { phone: hi ? `${name} का नंबर एक बार कार्ड में डाल दीजिए, मैं याद रखूँगी।` : `I don't have ${name}'s number yet. Add it on the card once and I'll remember it.`,
    email: hi ? `${name} का ईमेल एक बार कार्ड में डाल दीजिए।` : `Add ${name}'s email on the card once and I'll remember it.`,
    vpa: hi ? `${name} की UPI ID एक बार कार्ड में डाल दीजिए, मैं याद रखूँगी।` : `Add ${name}'s UPI ID on the card once and I'll remember it.` };
  switch (i.action) {
    case "call": return need ? ask.phone : hi ? `${name} को कॉल करने के लिए Call दबाइए।` : `Ready to call ${name}. Tap Call.`;
    case "sms": return need ? ask.phone : hi ? `${name} के लिए मैसेज तैयार है, Send दबाइए।` : `Your message to ${name} is ready. Tap Send.`;
    case "whatsapp": return need ? (hi ? `व्हाट्सऐप मैसेज तैयार है। नंबर डालिए या व्हाट्सऐप में ${name} को चुनिए।` : `Your WhatsApp message is ready. Add ${name}'s number, or pick them in WhatsApp.`)
      : hi ? `${name} के लिए व्हाट्सऐप मैसेज तैयार है, Send दबाइए।` : `Your WhatsApp message to ${name} is ready. Tap Send.`;
    case "email": return need ? ask.email : hi ? `ईमेल तैयार है, Open email दबाइए।` : `Your email to ${name} is ready. Tap Open email.`;
    case "navigate": return hi ? `${i.target} का रास्ता तैयार है, Start दबाइए।` : `Directions to ${i.target} are ready. Tap Start.`;
    case "ride": {
      const app = RIDE_NAME[p.app] || (hi ? "कैब ऐप" : "a ride app");
      const to = p.destination ? (hi ? `${p.destination} के लिए ` : ` to ${p.destination}`) : "";
      return hi ? `${to}${app} खोलने के लिए बटन दबाइए।` : `Tap to open ${app}${to}.`;
    }
    case "pay": {
      if (need) return ask.vpa;
      const amt = p.amount ? rupees(p.amount) + " " : "";
      const how = i.platform === "desktop" ? (hi ? "किसी भी UPI ऐप से QR स्कैन कीजिए।" : "Scan the QR with any UPI app.")
        : (hi ? "UPI ऐप खोलने के लिए Pay दबाइए।" : "Tap Pay to open your UPI app.");
      return hi ? `${name} को ${amt}भेजने के लिए ${how} पेमेंट हुआ या नहीं, ये UPI ऐप में देखिए।`
        : `To pay ${amt}to ${name}: ${how} Check your UPI app to see whether it went through.`;
    }
    case "calendar.add": return hi ? `"${i.target}" ${whenText(p)} के लिए तैयार है, Add to calendar दबाइए।` : `"${i.target}" on ${whenText(p)} is ready. Tap Add to calendar.`;
    case "app.open":
      if (opened === true) return hi ? `${i.target} खोल रही हूँ।` : `Opening ${i.target}.`;
      if (opened === false) return hi ? `इस फ़ोन पर ${i.target} नहीं मिला।` : `I couldn't find ${i.target} on this phone.`;
      if (i.platform === "desktop") {
        return i.url ? (hi ? `${i.target} खोलने के लिए Open दबाइए।` : `Tap Open for ${i.target} on the web.`)
          : (hi ? `${i.target} फ़ोन का ऐप है, इसे फ़ोन पर Saathi से खुलवाइए।` : `${i.target} is a phone app. Ask me on your phone and I'll open it there.`);
      }
      if (!i.url) {
        return hi ? `Chrome से ${i.target} नहीं खुलता। Saathi का Android ऐप खोलकर वहाँ कहिए, वो सीधे खोल देगा।`
          : `Chrome can't open ${i.target}. Ask me in the Saathi Android app and I'll open it directly.`;
      }
      return hi ? `${i.target} खोलने के लिए Open दबाइए।` : `Tap Open to start ${i.target}.`;
    case "copy": return copied ? (hi ? "कॉपी हो गया।" : "Copied.") : (hi ? "कॉपी करने के लिए Copy दबाइए।" : "Tap Copy to copy it.");
    case "share": return hi ? "शेयर करने के लिए Share दबाइए।" : "Tap Share to send it.";
    default: return hi ? "हो गया।" : "Done.";
  }
}
