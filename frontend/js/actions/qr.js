// QR codes for UPI on a computer (scan with the phone's UPI app). qrcode-generator (MIT) from frontend/vendor/qr/
// (scripts/setup/fetch_vendor.py), else the CDN. Loaded the first time a QR is needed.
const SOURCES = ["/static/vendor/qr/qrcode.js", "https://cdn.jsdelivr.net/npm/qrcode-generator@1.4.4/qrcode.js"];
let loading = null;

function load() {
  if (window.qrcode) return Promise.resolve(window.qrcode);
  loading ??= SOURCES.reduce((p, src) => p.catch(() => new Promise((ok, fail) => {
    const s = Object.assign(document.createElement("script"), { src, async: true });
    s.onload = () => (window.qrcode ? ok(window.qrcode) : fail(new Error("no qrcode")));
    s.onerror = () => { s.remove(); fail(new Error(`couldn't load ${src}`)); };
    document.head.append(s);
  })), Promise.reject(new Error("start"))).catch((e) => { loading = null; throw e; });
  return loading;
}

/** An <svg> element for `text`, or null if the library can't be loaded (offline with no vendor copy). */
export async function qrSvg(text, { size = 184, label = "QR code" } = {}) {
  try {
    const qrcode = await load();
    const q = qrcode(0, "M");   // size picked automatically, medium error correction
    q.addData(text);
    q.make();
    const n = q.getModuleCount(), quiet = 4, total = n + quiet * 2;
    let d = "";
    for (let r = 0; r < n; r++) for (let c = 0; c < n; c++) if (q.isDark(r, c)) d += `M${c + quiet} ${r + quiet}h1v1h-1z`;
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", `0 0 ${total} ${total}`);
    svg.setAttribute("width", size);
    svg.setAttribute("height", size);
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", label);
    svg.setAttribute("shape-rendering", "crispEdges");
    svg.innerHTML = `<rect width="${total}" height="${total}" fill="#fff"/><path d="${d}" fill="#111"/>`;
    return svg;
  } catch {
    return null;
  }
}
