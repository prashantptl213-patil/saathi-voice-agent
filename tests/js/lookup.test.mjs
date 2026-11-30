// Element lookup for voice actions, on a tiny fake DOM. Run: node --test tests/js
import assert from "node:assert/strict";
import { test } from "node:test";

import { findElement, labelsOf, normalize, similarity } from "../../frontend/js/actions/lookup.js";

/** A minimal stand-in for a DOM element. */
function el({ tag = "button", text = "", attrs = {}, id = "", labels = [] } = {}) {
  return { tagName: tag.toUpperCase(), textContent: text, id, labels: labels.map((t) => ({ textContent: t })),
    getAttribute: (a) => attrs[a] ?? null };
}

const page = {
  email: el({ tag: "input", labels: ["Email address"], attrs: { name: "email", type: "email" } }),
  phone: el({ tag: "input", attrs: { placeholder: "Phone number" } }),
  search: el({ tag: "input", attrs: { "aria-label": "Search chats", type: "search" } }),
  saveDraft: el({ text: "Save draft" }),
  saveSend: el({ text: "Save and send" }),
  settings: el({ text: "", attrs: { "aria-label": "Settings" } }),
  labelled: el({ tag: "input", attrs: { "aria-labelledby": "lbl" } }),
  newChat: el({ text: "New chat", id: "newChat" }),
};
const byId = (id) => (id === "lbl" ? { textContent: "Promo code" } : null);
const all = Object.values(page);

test("normalize drops filler words and punctuation", () => {
  assert.equal(normalize("The  E-mail field!"), "e mail");
  assert.equal(normalize("Save button"), "save");
  assert.equal(normalize("ईमेल वाला"), "ईमेल");
});

test("similarity ranks exact > contained > misspelt > unrelated", () => {
  assert.equal(similarity("save", "save"), 1);
  assert.ok(similarity("email", "email address") > 0.85);
  assert.ok(similarity("setings", "settings") > 0.8);
  assert.ok(similarity("save", "delete account") < 0.5);
});

test("labels come from aria-label, labelledby, <label>, placeholder, name, id, text", () => {
  assert.deepEqual(labelsOf(page.email).map((l) => l.source), ["label", "name"]);
  assert.equal(labelsOf(page.labelled, byId)[0].text, "Promo code");
  assert.equal(labelsOf(page.phone)[0].source, "placeholder");
});

test("exact match", () => {
  const r = findElement("settings", all, { byId });
  assert.equal(r.status, "ok");
  assert.equal(r.element, page.settings);
  assert.equal(findElement("Promo code", all, { byId }).element, page.labelled);
});

test("fuzzy match: partial label, misspelling, ASR-style spacing", () => {
  assert.equal(findElement("email", all, { byId }).element, page.email);
  assert.equal(findElement("phone", all, { byId }).element, page.phone);
  assert.equal(findElement("setings", all, { byId }).element, page.settings);
  assert.equal(findElement("new chat button", all, { byId }).element, page.newChat);
});

test("ambiguous: two close matches are returned as options", () => {
  const r = findElement("save", all, { byId });
  assert.equal(r.status, "ambiguous");
  assert.deepEqual(r.options, ["Save draft", "Save and send"]);
  // the full label picks one
  assert.equal(findElement("save and send", all, { byId }).element, page.saveSend);
});

test("an exact match wins over partial ones", () => {
  const save = el({ text: "Save" });
  assert.equal(findElement("save", [...all, save], { byId }).element, save);
});

test("not found", () => {
  assert.deepEqual(findElement("delete my account", all, { byId }), { status: "not_found" });
  assert.deepEqual(findElement("", all, { byId }), { status: "not_found" });
  assert.deepEqual(findElement("save", [], { byId }), { status: "not_found" });
});
