// Rich answer cards under a reply (made by app/cards.py): weather, cricket, reminder, note.
import { api } from "./api.js";
import { h } from "./dom.js";
import { emit } from "./state.js";
import { toast } from "./toast.js";

const deg = (x) => (x == null ? "–" : `${x}°`);

function weather(c) {
  const el = h("div", { class: "card weather-card" },
    h("div", { class: "wc-now" },
      h("div", { class: "wc-icon", "aria-hidden": "true", text: c.icon }),
      h("div", { class: "wc-main" },
        h("div", { class: "wc-temp", text: deg(c.temp) }),
        h("div", { class: "wc-cond", text: c.condition || "" })),
      h("div", { class: "wc-place" },
        h("b", { text: c.place || "" }), h("small", { text: c.region || "" }))),
    h("div", { class: "wc-stats" },
      stat("Feels like", deg(c.feels)), stat("Humidity", c.humidity != null ? `${c.humidity}%` : "–"),
      stat("Wind", c.wind != null ? `${c.wind} km/h` : "–")));
  if (c.days && c.days.length) {
    el.append(h("div", { class: "wc-days" }, ...c.days.map((d, i) => h("div", { class: "wc-day", title: d.condition || "" },
      h("span", { class: "d-name", text: i === 0 ? "Today" : d.day }),
      h("span", { class: "d-icon", "aria-hidden": "true", text: d.icon }),
      h("span", { class: "d-temp" }, h("b", { text: deg(d.max) }), " ", h("small", { text: deg(d.min) })),
      d.rain != null ? h("span", { class: "d-rain", text: `💧 ${d.rain}%` }) : null))));
  }
  el.append(h("div", { class: "card-foot", text: `Source: ${c.source || "Open-Meteo"}` }));
  return el;
}

function stat(label, value) {
  return h("div", { class: "wc-stat" }, h("small", { text: label }), h("b", { text: value }));
}

function cricket(c) {
  const el = h("div", { class: "card cricket-card" });
  const body = h("div", { class: "cc-body" });
  const stamp = h("small", { class: "cc-time" });
  const refresh = h("button", { type: "button", class: "btn small", text: "↻ Refresh" });
  el.append(h("div", { class: "card-head" }, h("b", { text: "🏏 Live cricket" }), stamp, refresh), body,
    h("div", { class: "card-foot", text: `Source: ${c.source || "web"}` }));
  fill(c);
  function fill(card) {
    body.innerHTML = "";
    if (card.matches) {
      for (const m of card.matches) {
        body.append(h("div", { class: "cc-match" },
          h("div", { class: "cc-title" }, h("b", { text: m.match || "" }), m.type ? h("span", { class: "tag", text: m.type.toUpperCase() }) : null),
          ...(m.score || []).map((s) => h("div", { class: "cc-score", text: s })),
          h("div", { class: "cc-status", text: m.status || "" })));
      }
    } else {
      for (const r of card.headlines || []) {
        body.append(h("a", { class: "cc-headline", href: r.url, target: "_blank", rel: "noopener noreferrer" },
          h("span", { text: r.title }), h("small", { text: r.site || "" })));
      }
    }
    stamp.textContent = `Updated ${new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}`;
  }
  async function reload() {
    refresh.disabled = true;
    try { const r = await api.cricket(c.query || ""); if (r.card) fill(r.card); }
    catch { /* keep what we have */ }
    refresh.disabled = false;
  }
  refresh.addEventListener("click", reload);
  // live matches: refresh every 30 s while this card is on screen, for up to 20 minutes
  const started = Date.now();
  const timer = setInterval(() => {
    if (!el.isConnected || Date.now() - started > 20 * 60000) { clearInterval(timer); return; }
    const r = el.getBoundingClientRect();
    if (r.bottom > 0 && r.top < innerHeight && document.visibilityState === "visible") reload();
  }, 30000);
  return el;
}

function reminder(c) {
  const el = h("div", { class: "card reminder-card" });
  const actions = h("div", { class: "card-actions" },
    h("button", { type: "button", class: "btn small", text: "All reminders", onclick: () => emit("open-page", "notes") }),
    h("button", { type: "button", class: "btn small danger", text: "Cancel it", onclick: async (e) => {
      e.target.disabled = true;
      try { await api.cancelReminder(c.id); el.classList.add("done"); actions.replaceChildren(h("span", { class: "hint", text: "Cancelled" })); emit("personal-changed"); }
      catch (err) { e.target.disabled = false; toast(err.message.includes("not found") ? "Already done or cancelled" : err.message, { type: "error" }); }
    } }));
  el.append(h("div", { class: "rc-icon", "aria-hidden": "true", text: "⏰" }),
    h("div", { class: "rc-main" }, h("b", { text: c.text }), h("small", { text: c.due || "" })), actions);
  return el;
}

function note(c) {
  return h("div", { class: "card reminder-card note-card" },
    h("div", { class: "rc-icon", "aria-hidden": "true", text: "📝" }),
    h("div", { class: "rc-main" }, h("b", { text: c.text }), h("small", { text: "Saved to your notes" })),
    h("div", { class: "card-actions" },
      h("button", { type: "button", class: "btn small", text: "Open notes", onclick: () => emit("open-page", "notes") })));
}

const RENDER = { weather, cricket, reminder, note };

export function renderCard(card) {
  const fn = card && RENDER[card.kind];
  return fn ? fn(card) : null;
}
