// The right-hand drawer and its tabs. Each tab lives in its own file in this folder.
import { $ } from "../core/dom.js";
import { app } from "../core/state.js";
import { bindDocs, refreshDocs, upload } from "./docs.js";
import { addTurn, renderLatency } from "./latency.js";
import { bindLists, refreshLists } from "./lists.js";
import { bindNotes, refreshPersonal } from "./notes.js";
import { bindSettings, fillSettings, loadModels, refreshMemories, refreshPush, syncSettingsForm } from "./settings.js";

export { fillSettings, loadModels, refreshDocs, refreshLists, refreshMemories, refreshPersonal, syncSettingsForm, upload };

const TITLES = { docs: "Documents", personal: "Notes & Reminders", lists: "Lists", settings: "Settings", latency: "Latency" };
const ON_OPEN = {
  docs: refreshDocs, personal: refreshPersonal, lists: refreshLists, latency: renderLatency,
  settings: () => { refreshMemories(); refreshPush(); },
};
let current = "docs";

export function open(tab = current) {
  $("drawer").hidden = false;
  $("app").classList.add("drawer-open");
  $("drawerBtn").setAttribute("aria-expanded", "true");
  select(tab);
  if (window.matchMedia("(max-width: 767px)").matches) $("scrim").hidden = false;
}

export function close() {
  $("drawer").hidden = true;
  $("app").classList.remove("drawer-open");
  $("drawerBtn").setAttribute("aria-expanded", "false");
  if (!$("app").classList.contains("sb-mobile-open")) $("scrim").hidden = true;
}

export const isOpen = () => !$("drawer").hidden;

export function select(tab) {
  current = tab;
  document.querySelectorAll(".tab").forEach((t) => {
    const on = t.dataset.tab === tab;
    t.setAttribute("aria-selected", String(on));
    t.tabIndex = on ? 0 : -1;
    $(`panel-${t.dataset.tab}`).hidden = !on;
  });
  $("drawerTitle").textContent = TITLES[tab];
  ON_OPEN[tab]?.();
}

export function recordLatency(entry) {
  addTurn(entry);
  if (isOpen() && current === "latency") renderLatency();
}

export function init() {
  document.querySelectorAll(".tab").forEach((t) => t.addEventListener("click", () => select(t.dataset.tab)));
  // arrow keys move between tabs
  $("drawer").querySelector(".tabs").addEventListener("keydown", (e) => {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    const tabs = [...document.querySelectorAll(".tab")];
    const i = tabs.findIndex((t) => t.dataset.tab === current);
    const next = tabs[(i + (e.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
    select(next.dataset.tab);
    next.focus();
  });
  $("drawerClose").addEventListener("click", close);
  bindDocs();
  bindNotes();
  bindLists();
  bindSettings();
  syncSettingsForm();
  app.drawer = { open, close, select };
}
