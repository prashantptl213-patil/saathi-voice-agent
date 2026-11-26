// Clipboard, the system share sheet and calendar (.ics) files, each with a fallback for browsers without it.

/** Copy text. Returns true when it worked. */
export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    // older browsers, or http:// on a phone (no clipboard API outside secure pages)
    const ta = Object.assign(document.createElement("textarea"), { value: text });
    ta.setAttribute("readonly", "");
    ta.style.cssText = "position:fixed;opacity:0;top:0";
    document.body.append(ta);
    ta.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch { /* not allowed */ }
    ta.remove();
    return ok;
  }
}

export const canShare = () => typeof navigator.share === "function";

/** The phone's share sheet; copies instead where there is none. Returns "shared" | "copied" | "cancelled" | "failed". */
export async function shareText({ title = "Saathi", text = "", url } = {}) {
  if (canShare()) {
    try {
      await navigator.share({ title, text, ...(url ? { url } : {}) });
      return "shared";
    } catch (e) {
      if (e?.name === "AbortError") return "cancelled";
    }
  }
  return (await copyText([text, url].filter(Boolean).join("\n"))) ? "copied" : "failed";
}

// ---- calendar files (RFC 5545), opened by Google Calendar, Outlook and Apple Calendar
const esc = (s) => String(s || "").replace(/\\/g, "\\\\").replace(/\n/g, "\\n").replace(/([,;])/g, "\\$1");
const p2 = (n) => String(n).padStart(2, "0");
const utc = (d) => d.toISOString().replace(/[-:]/g, "").replace(/\.\d{3}/, "");
const ymd = (d) => `${d.getFullYear()}${p2(d.getMonth() + 1)}${p2(d.getDate())}`;

/** One event as .ics text. start/end are Dates; allDay events use local dates. */
export function icsEvent({ title, start, end, allDay = false, location = "", description = "", now = new Date() }) {
  const lines = [
    "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Saathi//Voice Companion//EN", "CALSCALE:GREGORIAN", "BEGIN:VEVENT",
    `UID:${start.getTime()}-${Math.random().toString(36).slice(2, 10)}@saathi`,
    `DTSTAMP:${utc(now)}`,
    allDay ? `DTSTART;VALUE=DATE:${ymd(start)}` : `DTSTART:${utc(start)}`,
    allDay ? `DTEND;VALUE=DATE:${ymd(end)}` : `DTEND:${utc(end)}`,
    `SUMMARY:${esc(title)}`,
    location && `LOCATION:${esc(location)}`,
    description && `DESCRIPTION:${esc(description)}`,
    "END:VEVENT", "END:VCALENDAR",
  ].filter(Boolean);
  return lines.join("\r\n") + "\r\n";
}

export function downloadIcs(event) {
  const blob = new Blob([icsEvent(event)], { type: "text/calendar;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = Object.assign(document.createElement("a"), { href: url, download: `${(event.title || "event").replace(/[^\w\s-]/g, "").trim() || "event"}.ics` });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
}
