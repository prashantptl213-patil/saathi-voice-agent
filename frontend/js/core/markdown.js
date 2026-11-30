// Minimal, safe markdown for the text view (TTS gets clean text from the server separately).
// Everything is HTML-escaped first; only a small whitelist of constructs is turned into tags.
import { escapeHtml } from "./dom.js";

function inline(s) {
  const codes = [];
  s = s.replace(/`([^`\n]+)`/g, (_, c) => { codes.push(c); return `\u0000${codes.length - 1}\u0000`; });
  s = s.replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>");
  s = s.replace(/(^|[^*\w])\*([^*\n]+)\*(?!\w)/g, "$1<em>$2</em>");
  s = s.replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
  s = s.replace(/(^|[\s(])(https?:\/\/[^\s<)]+)/g, '$1<a href="$2" target="_blank" rel="noopener noreferrer">$2</a>');
  s = s.replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${codes[+i]}</code>`);
  return s;
}

export function renderMarkdown(src) {
  const lines = escapeHtml(src || "").split("\n");
  let html = "", para = [], i = 0;
  const flush = () => { if (para.length) { html += `<p>${inline(para.join("<br>"))}</p>`; para = []; } };
  while (i < lines.length) {
    const l = lines[i];
    if (/^```/.test(l)) {
      flush();
      const buf = [];
      i++;
      while (i < lines.length && !/^```/.test(lines[i])) buf.push(lines[i++]);
      i++;
      html += `<pre><button class="copy-code" type="button" aria-label="Copy code">Copy</button><code>${buf.join("\n")}</code></pre>`;
      continue;
    }
    let m = l.match(/^(#{1,3})\s+(.*)$/);
    if (m) { flush(); const n = m[1].length + 2; html += `<h${n}>${inline(m[2])}</h${n}>`; i++; continue; }
    if (/^\s*[-*•]\s+/.test(l)) {
      flush(); html += "<ul>";
      while (i < lines.length && /^\s*[-*•]\s+/.test(lines[i])) html += `<li>${inline(lines[i++].replace(/^\s*[-*•]\s+/, ""))}</li>`;
      html += "</ul>"; continue;
    }
    if (/^\s*\d+[.)]\s+/.test(l)) {
      flush(); html += "<ol>";
      while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) html += `<li>${inline(lines[i++].replace(/^\s*\d+[.)]\s+/, ""))}</li>`;
      html += "</ol>"; continue;
    }
    if (!l.trim()) { flush(); i++; continue; }
    para.push(l); i++;
  }
  flush();
  return html;
}
