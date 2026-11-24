// Rich answer cards under a reply (made by backend/agent/cards.py): weather, cricket, reminder, note.
import { api } from "../core/api.js";
import { h } from "../core/dom.js";
import { emit } from "../core/state.js";
import { toast } from "../core/toast.js";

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
    h("div", { class: "rc-main" }, h("b", { text: c.text }),
      h("small", { text: (c.due || "") + (c.repeat ? ` · repeats ${{ daily: "every day", weekdays: "on weekdays", weekly: "every week", monthly: "every month" }[c.repeat] || c.repeat}` : "") })), actions);
  return el;
}

function note(c) {
  return h("div", { class: "card reminder-card note-card" },
    h("div", { class: "rc-icon", "aria-hidden": "true", text: "📝" }),
    h("div", { class: "rc-main" }, h("b", { text: c.text }), h("small", { text: "Saved to your notes" })),
    h("div", { class: "card-actions" },
      h("button", { type: "button", class: "btn small", text: "Open notes", onclick: () => emit("open-page", "notes") })));
}

// ---- list: tick items right in the chat ----
function list(c) {
  const el = h("div", { class: "card list-card" });
  draw(c);
  function draw(lst) {
    const open = lst.items.filter((i) => !i.done).length;
    el.replaceChildren(
      h("div", { class: "card-head" }, h("b", { text: `${listIcon(lst.name)} ${title(lst.name)} list` }), h("small", { text: `${open} left` }),
        h("button", { type: "button", class: "btn small", text: "All lists", onclick: () => emit("open-page", "lists") })),
      lst.items.length
        ? h("ul", { class: "lc-items" }, ...lst.items.map((i) => h("li", { class: i.done ? "done" : "" },
          h("label", {}, h("input", { type: "checkbox", checked: i.done || null, onchange: async (e) => {
            try { draw(await api.editListItem(lst.id, i.id, { done: e.target.checked })); emit("lists-changed"); }
            catch (err) { e.target.checked = !e.target.checked; toast(err.message, { type: "error" }); }
          } }), h("span", { text: i.text })))))
        : h("p", { class: "hint", text: "This list is empty." }));
  }
  return el;
}
export const listIcon = (name) => (/shop|grocer|kirana|sabzi|market|buy/i.test(name || "") ? "🛒" : /pack|travel|trip/i.test(name || "") ? "🧳" : "📋");
export const title = (s) => (s || "").replace(/(^|\s)\S/g, (m) => m.toUpperCase());

// ---- timer: live countdown (the running timer itself floats at the bottom of the screen) ----
function timer(c) {
  const end = new Date(c.started).getTime() + c.seconds * 1000;
  const left = h("b", { class: "tc-left" });
  const el = h("div", { class: "card timer-card" }, h("div", { class: "rc-icon", "aria-hidden": "true", text: "⏱" }),
    h("div", { class: "rc-main" }, left, h("small", { text: c.label ? `Timer · ${c.label}` : "Timer" })));
  const upd = () => {
    const ms = end - Date.now();
    if (ms <= 0) { left.textContent = "Done"; el.classList.add("done"); clearInterval(iv); return; }
    const s = Math.ceil(ms / 1000), p = (n) => String(n).padStart(2, "0");
    left.textContent = s >= 3600 ? `${Math.floor(s / 3600)}:${p(Math.floor(s % 3600 / 60))}:${p(s % 60)}` : `${Math.floor(s / 60)}:${p(s % 60)}`;
  };
  const iv = setInterval(() => { if (!el.isConnected) clearInterval(iv); else upd(); }, 1000);
  upd();
  return el;
}

// ---- morning brief ----
function brief(c) {
  const el = h("div", { class: "card brief-card" });
  const rows = [];
  if (c.weather) {
    const w = c.weather;
    rows.push(h("div", { class: "bf-row" }, h("span", { class: "bf-ico", text: w.icon }),
      h("div", {}, h("b", { text: `${w.temp}° in ${w.place}` }),
        h("small", { text: `${w.condition || ""}${w.max != null ? ` · up to ${w.max}°` : ""}${w.rain != null ? ` · 💧 ${w.rain}%` : ""}` }))));
  }
  rows.push(h("div", { class: "bf-row" }, h("span", { class: "bf-ico", text: "⏰" }),
    h("div", {}, h("b", { text: c.reminders.length ? `${c.reminders.length} reminder${c.reminders.length > 1 ? "s" : ""} today` : "No reminders today" }),
      ...c.reminders.slice(0, 4).map((r) => h("small", { text: `${r.time} · ${r.text}` })))));
  for (const l of c.lists || []) {
    rows.push(h("div", { class: "bf-row" }, h("span", { class: "bf-ico", text: listIcon(l.name) }),
      h("div", {}, h("b", { text: `${title(l.name)}: ${l.open.length} left` }), h("small", { text: l.open.slice(0, 5).join(", ") }))));
  }
  if (c.note) rows.push(h("div", { class: "bf-row" }, h("span", { class: "bf-ico", text: "📝" }),
    h("div", {}, h("b", { text: "Latest note" }), h("small", { text: c.note }))));
  el.append(h("div", { class: "bf-head" }, h("b", { text: "☀️ Your day" }),
    h("small", { text: new Date().toLocaleDateString([], { weekday: "long", day: "numeric", month: "long" }) })), ...rows);
  return el;
}

function memory(c) {
  return h("div", { class: "card reminder-card note-card" },
    h("div", { class: "rc-icon", "aria-hidden": "true", text: "🧠" }),
    h("div", { class: "rc-main" }, h("b", { text: c.text }), h("small", { text: "Saathi will remember this" })),
    h("div", { class: "card-actions" },
      h("button", { type: "button", class: "btn small", text: "Manage memory", onclick: () => emit("open-page", "settings") })));
}

// ---- translate mode: what was said (the reply itself is the translation) ----
function translate(c) {
  return h("div", { class: "card translate-card" },
    h("small", { class: "tr-dir", text: `🌐 ${c.from} → ${c.to}` }),
    h("p", { class: "tr-src", text: c.source }));
}

const RENDER = { weather, cricket, reminder, note, list, timer, brief, memory, translate };

export function renderCard(card) {
  const fn = card && RENDER[card.kind];
  return fn ? fn(card) : null;
}
