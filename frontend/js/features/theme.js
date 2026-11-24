// Light / dark / system theme.
import { $, setIcon } from "../core/dom.js";
import { prefs } from "../core/state.js";

export const isDark = () =>
  prefs.theme === "dark" || (prefs.theme === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches);

export function applyTheme() {
  const root = document.documentElement;
  if (prefs.theme === "system") delete root.dataset.theme; else root.dataset.theme = prefs.theme;
  setIcon($("themeBtn"), isDark() ? "sun" : "moon");
  $("themeBtn").setAttribute("aria-label", isDark() ? "Switch to light theme" : "Switch to dark theme");
}
