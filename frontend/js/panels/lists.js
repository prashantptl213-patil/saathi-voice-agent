// Lists tab: shopping, to-do, packing...
import { api } from "../core/api.js";
import { $, h, iconBtn } from "../core/dom.js";
import { emit } from "../core/state.js";
import { toast } from "../core/toast.js";
import { undoable } from "../core/ui.js";
import { listIcon, title } from "../chat/cards.js";

let lists = [];
const hiddenLists = new Set();

export async function refreshLists() {
  try { lists = (await api.lists()).lists; } catch { return; }
  renderLists();
}

function replaceList(updated) {
  lists = lists.map((l) => (l.id === updated.id ? updated : l));
  renderLists();
  emit("lists-changed");
}

const report = (err) => toast(err.message, { type: "error" });

function listItem(l, i) {
  return h("li", { class: i.done ? "done" : "" },
    h("label", {}, h("input", { type: "checkbox", checked: i.done || null, onchange: async (e) => {
      try { replaceList(await api.editListItem(l.id, i.id, { done: e.target.checked })); }
      catch (err) { e.target.checked = !e.target.checked; report(err); }
    } }), h("span", { text: i.text })),
    iconBtn("x", `Remove ${i.text}`, async () => {
      try { replaceList(await api.deleteListItem(l.id, i.id)); } catch (err) { report(err); }
    }, { class: "icon-btn" }));
}

function listSection(l) {
  const open = l.items.filter((i) => !i.done).length, done = l.items.length - open;
  const input = h("input", { type: "text", maxlength: 120, placeholder: "Add an item…", "aria-label": `Add to ${l.name}` });
  const form = h("form", { class: "inline-form" }, input,
    h("button", { type: "submit", class: "btn small", "aria-label": `Add to ${l.name}` }, h("span", { text: "Add" })));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!input.value.trim()) return;
    try {
      const updated = await api.addListItem(l.id, input.value.trim());
      if (!updated) { input.value = ""; return; }   // offline: queued
      replaceList(updated);
      $("listsBox").querySelector(`[data-list="${l.id}"] .inline-form input`)?.focus();
    } catch (err) { report(err); }
  });
  const clearDone = done ? h("button", { type: "button", class: "btn small", text: `Clear ${done} done`, onclick: async () => {
    try { replaceList(await api.clearDone(l.id)); } catch (err) { report(err); }
  } }) : null;
  const remove = iconBtn("trash", `Delete the ${l.name} list`, () => undoable({
    message: `Deleted the ${l.name} list`,
    hide: () => { hiddenLists.add(l.id); renderLists(); },
    restore: () => { hiddenLists.delete(l.id); renderLists(); },
    commit: async () => { await api.deleteList(l.id); hiddenLists.delete(l.id); lists = lists.filter((x) => x.id !== l.id); },
  }), { class: "icon-btn" });
  return h("section", { class: "card-sec list-sec", dataset: { list: l.id } },
    h("div", { class: "sec-head" },
      h("h3", {}, `${listIcon(l.name)} ${title(l.name)}`, h("span", { class: "count", text: open ? String(open) : "" })),
      h("div", { class: "item-actions" }, clearDone, remove)),
    l.items.length ? h("ul", { class: "check-list" }, ...l.items.map((i) => listItem(l, i))) : h("p", { class: "hint", text: "Empty list." }),
    form);
}

function renderLists() {
  const shown = lists.filter((l) => !hiddenLists.has(l.id));
  $("listsBox").replaceChildren(...(shown.length ? shown.map(listSection)
    : [h("p", { class: "hint empty-lists", text: "No lists yet. Create one above, or just say “add milk to my shopping list”." })]));
}

export function bindLists() {
  $("listForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const name = $("listName").value.trim();
    if (!name) return;
    try { await api.createList(name); $("listName").value = ""; refreshLists(); } catch (err) { report(err); }
  });
}
