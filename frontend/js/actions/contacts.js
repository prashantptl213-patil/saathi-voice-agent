// People you call, message or pay by name ("Call Mom", "Pay Rahul 200"). Saved on this device only
// (localStorage), the first time a card asks for the number, email or UPI id. Never sent to the server.
const KEY = "saathi.contacts";

// one key for the many ways people say the same relation
const ALIAS = { mummy: "mom", mumma: "mom", mummyji: "mom", maa: "mom", ma: "mom", amma: "mom", mother: "mom", mom: "mom",
  papa: "dad", pappa: "dad", pitaji: "dad", father: "dad", dad: "dad", daddy: "dad", bhai: "brother", bhaiya: "brother",
  didi: "sister", behen: "sister", wife: "wife", biwi: "wife", husband: "husband", pati: "husband" };

export const key = (name) => {
  const k = String(name || "").toLowerCase().replace(/^(?:my|meri|mere|mera)\s+/, "").replace(/\s+ji$/, "").replace(/\s+/g, " ").trim();
  return ALIAS[k] || k;
};

function load() {
  try { return JSON.parse(localStorage.getItem(KEY) || "{}") || {}; } catch { return {}; }
}

export function get(name) {
  return load()[key(name)] || null;
}

/** Merge { phone, email, vpa } into a contact. */
export function save(name, patch) {
  const all = load(), k = key(name);
  if (!k) return;
  all[k] = { ...(all[k] || {}), ...Object.fromEntries(Object.entries(patch).filter(([, v]) => v)), name: String(name).trim() };
  try { localStorage.setItem(KEY, JSON.stringify(all)); } catch { /* private mode: works for this card only */ }
}

export function remove(name) {
  const all = load();
  delete all[key(name)];
  try { localStorage.setItem(KEY, JSON.stringify(all)); } catch { /* ignore */ }
}

export const all = () => Object.values(load());

/** The shape intents.parse() expects. */
export const book = () => ({ get, names: Object.keys(load()) });
