// Find a page element by the label a person would say ("the email field", "save button").
// Pure functions over a tiny element interface (getAttribute, labels, textContent, id, tagName), so they are
// tested in Node without a browser (tests/js/lookup.test.mjs).
//
// Label sources, best first: aria-label, aria-labelledby, <label>, placeholder, name, id, title/alt, visible text.

const SOURCE_WEIGHT = { aria: 1, labelledby: 1, label: 1, placeholder: 0.97, name: 0.93, id: 0.9, title: 0.95, text: 0.97 };

export function normalize(s) {
  return String(s || "")
    .toLowerCase()
    .replace(/[_\-]+/g, " ")
    .replace(/[^\p{L}\p{M}\p{N}@.\s]+/gu, " ")
    .replace(/\b(the|a|an|button|field|box|link|tab|checkbox|option|wala|waala|vala)\b/g, " ")
    .replace(/(^|\s)(वाला|वाली|वाले|बटन)(?=\s|$)/g, " ")   // \b doesn't work for Devanagari
    .replace(/\s+/g, " ")
    .trim();
}

function levenshtein(a, b) {
  if (a === b) return 0;
  const m = a.length, n = b.length;
  if (!m || !n) return Math.max(m, n);
  let prev = Array.from({ length: n + 1 }, (_, j) => j);
  for (let i = 1; i <= m; i++) {
    const cur = [i];
    for (let j = 1; j <= n; j++) cur[j] = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
    prev = cur;
  }
  return prev[n];
}

/** 0..1 similarity of two normalized labels: exact 1, containment ~0.85-0.95, otherwise word overlap or spelling. */
export function similarity(a, b) {
  if (!a || !b) return 0;
  if (a === b) return 1;
  const [s, l] = a.length <= b.length ? [a, b] : [b, a];
  if (new RegExp(`(^|\\s)${s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(\\s|$)`).test(l)) return 0.85 + 0.1 * (s.length / l.length);
  const wa = new Set(a.split(" ")), wb = new Set(b.split(" "));
  const inter = [...wa].filter((w) => wb.has(w)).length;
  const jaccard = inter / new Set([...wa, ...wb]).size;
  const spell = 1 - levenshtein(a, b) / Math.max(a.length, b.length);
  return Math.max(jaccard * 0.9, spell);
}

/** Labels of an element, best source first: [{ text, source }]. */
export function labelsOf(el, byId = () => null) {
  const out = [];
  const add = (text, source) => { const t = String(text || "").replace(/\s+/g, " ").trim(); if (t) out.push({ text: t, source }); };
  add(el.getAttribute?.("aria-label"), "aria");
  for (const id of String(el.getAttribute?.("aria-labelledby") || "").split(/\s+/).filter(Boolean)) add(byId(id)?.textContent, "labelledby");
  for (const l of el.labels || []) add(l.textContent, "label");
  add(el.getAttribute?.("placeholder"), "placeholder");
  add(el.getAttribute?.("name"), "name");
  add(el.id, "id");
  add(el.getAttribute?.("title") || el.getAttribute?.("alt"), "title");
  const text = String(el.textContent || "").replace(/\s+/g, " ").trim();
  if (text && text.length <= 80) add(text, "text");
  return out;
}

/** The name to say back to the user ("I found 'Save draft' and 'Save and send'"). */
export function displayName(el, byId) {
  const ls = labelsOf(el, byId);
  return (ls.find((l) => l.source === "text" || l.source === "aria" || l.source === "label") || ls[0] || { text: "" }).text;
}

/**
 * Pick the element whose label best matches `label`.
 * Returns { status: "ok", element, score } | { status: "ambiguous", options: [names] } | { status: "not_found" }.
 */
export function findElement(label, candidates, { byId = () => null, threshold = 0.72, margin = 0.05 } = {}) {
  const want = normalize(label);
  if (!want) return { status: "not_found" };
  const scored = [];
  for (const el of candidates) {
    let best = 0;
    for (const { text, source } of labelsOf(el, byId)) {
      best = Math.max(best, similarity(want, normalize(text)) * (SOURCE_WEIGHT[source] ?? 0.9));
    }
    if (best >= threshold) scored.push({ el, score: best });
  }
  if (!scored.length) return { status: "not_found" };
  scored.sort((x, y) => y.score - x.score);
  const top = scored[0];
  const close = scored.filter((s) => s.score >= top.score - margin);
  // one exact match beats any number of partial ones
  const exact = close.filter((s) => s.score >= 0.999);
  if (close.length === 1 || exact.length === 1) return { status: "ok", element: (exact[0] || top).el, score: top.score };
  const names = [...new Set(close.map((s) => displayName(s.el, byId)).filter(Boolean))];
  if (names.length <= 1) return { status: "ok", element: top.el, score: top.score };  // same control twice
  return { status: "ambiguous", options: names.slice(0, 4) };
}
