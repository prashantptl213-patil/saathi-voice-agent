// Latency tab: where the time went in the last few turns.
import { $, h } from "../core/dom.js";

const turns = [];
const SEG = [
  ["upload", "upload", "#94a3b8"], ["stt", "STT", "#14b8a6"], ["llm", "LLM first token", "#8b5cf6"],
  ["chunk", "first chunk", "#60a5fa"], ["tts", "TTS", "#f0954f"], ["play", "→ playback", "#64748b"],
];

export function addTurn(entry) {
  turns.unshift(entry);
  if (turns.length > 30) turns.pop();
}

function table() {
  const body = h("tbody");
  for (const t of turns) {
    const m = t.timings || {};
    body.append(h("tr", {},
      h("td", { text: `#${t.turn} ${t.engine || ""}` }), h("td", { text: m.stt_done ?? "–" }),
      h("td", { text: m.llm_first_token ?? "–" }), h("td", { text: m.first_tts_done ?? "–" }),
      h("td", { text: t.e2e != null ? Math.round(t.e2e) : "–" })));
  }
  return h("table", { class: "lat-table" },
    h("thead", {}, h("tr", {}, ...["turn", "stt", "llm", "tts", "e2e"].map((x) => h("th", { scope: "col", text: x })))), body);
}

function bar(t) {
  const m = t.timings || {};
  const stt = m.stt_done || 0, llm = m.llm_first_token || stt, chunk = m.first_sentence_ready || llm, tts = m.first_tts_done || chunk;
  const up = t.upload || 0;
  const seg = { upload: up, stt, llm: llm - stt, chunk: chunk - llm, tts: tts - chunk,
    play: t.e2e != null ? Math.max(0, t.e2e - (t.vadSilence || 0) - up - tts) : 0 };
  const sum = Object.values(seg).reduce((a, b) => a + Math.max(0, b), 0) || t.e2e || m.first_audio_sent || m.turn_done || 1;
  const el = h("div", { class: "lat-bar", role: "img", "aria-label": `Turn ${t.turn} latency breakdown` });
  for (const [k, , color] of SEG) {
    el.append(h("i", { style: `width:${(Math.max(0, seg[k]) / sum) * 100}%;background:${color}`, title: `${k}: ${Math.round(seg[k])} ms` }));
  }
  return el;
}

const pct = (xs, p) => {
  const s = xs.filter((x) => typeof x === "number").sort((a, b) => a - b);
  return s.length ? Math.round(s[Math.max(0, Math.ceil(p * s.length) - 1)]) : null;   // nearest rank
};

function summary() {
  const col = (f) => turns.map(f);
  const rows = [
    ["Speech-to-text", col((t) => t.timings?.stt_done)],
    ["Model first word", col((t) => t.timings?.llm_first_token)],
    ["First voice ready", col((t) => t.timings?.first_tts_done)],
    ["You stop → Saathi speaks", col((t) => t.e2e)],
  ];
  const fmt = (v) => (v == null ? "–" : `${v} ms`);
  return h("table", { class: "lat-table lat-summary" },
    h("thead", {}, h("tr", {}, ...["", "p50", "p95"].map((x) => h("th", { scope: "col", text: x })))),
    h("tbody", {}, ...rows.map(([name, xs]) => h("tr", {}, h("th", { scope: "row", text: name }),
      h("td", { text: fmt(pct(xs, 0.5)) }), h("td", { text: fmt(pct(xs, 0.95)) })))));
}

export function renderLatency() {
  $("latLegend").replaceChildren(...SEG.map(([, label, color]) => h("span", {}, h("i", { style: `background:${color}` }), label)));
  const box = $("latList");
  if (!turns.length) { box.replaceChildren(h("p", { class: "hint", text: "No turns yet." })); return; }
  box.replaceChildren(h("p", { class: "hint", text: `Last ${turns.length} turn${turns.length > 1 ? "s" : ""}` }), summary(), table());
  for (const t of turns.slice(0, 8)) box.append(h("div", { class: "hint", text: `#${t.turn} · ${t.text ? t.text.slice(0, 40) : ""}` }), bar(t));
}
