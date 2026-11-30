// Documents tab: upload files Saathi can answer questions from.
import { api } from "../core/api.js";
import { $, h, iconBtn } from "../core/dom.js";
import { toast } from "../core/toast.js";
import { ask } from "../core/ui.js";
import { renderList } from "./common.js";

export async function refreshDocs() {
  const ul = $("docList");
  try {
    const r = await api.docs();
    renderList(ul, r.files, (f) => h("li", {},
      h("span", {}, f.name, " ", h("small", { text: `· ${f.chunks} chunks` })),
      iconBtn("trash", `Delete ${f.name}`, async () => {
        const r = await ask({ title: "Remove this document?", body: `“${f.name}” will be removed from your documents and its search index.`,
          confirm: "Remove", danger: true });
        if (!r.ok) return;
        try { await api.deleteDoc(f.name); refreshDocs(); toast(`Removed ${f.name}`, { type: "ok" }); }
        catch (e) { toast("Delete failed: " + e.message, { type: "error" }); }
      }, { class: "icon-btn" })), "No documents yet. Drop a PDF, DOCX or text file above.");
  } catch { renderList(ul, [], null, "Could not load documents"); }
}

export async function upload(files) {
  if (!files || !files.length) return;
  const title = $("dropTitle");
  title.textContent = "Indexing…";
  try {
    const r = await api.uploadDocs(files);
    toast(`Added ${r.added.map((a) => `${a.name} (${a.chunks} chunks)`).join(", ")}`, { type: "ok" });
  } catch (e) {
    toast("Upload failed: " + e.message, { type: "error", timeout: 8000 });
  } finally {
    title.textContent = "Drop files or click to upload";
    refreshDocs();
  }
}

export function bindDocs() {
  $("fileInput").addEventListener("change", (e) => { upload(e.target.files); e.target.value = ""; });
  const drop = $("drop");
  drop.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); $("fileInput").click(); } });
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); upload(e.dataTransfer.files); });
}
