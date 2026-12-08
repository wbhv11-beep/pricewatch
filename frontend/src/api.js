// Small helper for talking to the backend. Cookies (the login session) are sent automatically.
export async function api(path, options = {}) {
  const res = await fetch(`/api${path}`, { credentials: "include", ...options });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      detail = (await res.json()).detail || detail;
    } catch (e) {
      /* response had no JSON body */
    }
    const err = new Error(detail);
    err.status = res.status;
    throw err;
  }
  return res.json();
}

export const rupees = (x) => (x == null ? "-" : `₹${Math.round(x).toLocaleString("en-IN")}`);
export const compactRupees = (x) => {
  if (x == null) return "-";
  if (x >= 100000) return `₹${(x / 100000).toFixed(1)}L`;
  if (x >= 10000) return `₹${(x / 1000).toFixed(1)}k`;
  return rupees(x);
};
export const monthYear = (iso) => (iso ? new Date(iso).toLocaleDateString("en-IN", { month: "short", year: "numeric" }) : "-");
export const percent = (x, d = 0) => (x == null ? "-" : `${(x * 100).toFixed(d)}%`);

export function predictedWindow(s) {
  if (!s.has_forecast) return "no forecast yet";
  if (s.overdue) return "overdue: could happen any time";
  const farAway = (new Date(s.hi_date) - new Date()) / (365 * 24 * 3600 * 1000) > 5;
  return `${monthYear(s.lo_date)} to ${farAway ? "5+ years away" : monthYear(s.hi_date)} (most likely ${monthYear(s.pred_date)})`;
}

export const BAND = {
  High: { color: "#ef4444", soft: "#fee2e2", text: "#b91c1c" },
  Medium: { color: "#f59e0b", soft: "#fef3c7", text: "#b45309" },
  Low: { color: "#22c55e", soft: "#dcfce7", text: "#15803d" },
};
const PALETTE = ["#4f46e5", "#0ea5a4", "#e11d48", "#d97706", "#7c3aed", "#0284c7", "#16a34a", "#c026d3"];
export const avatarColor = (name) => PALETTE[[...name].reduce((a, ch) => a + ch.charCodeAt(0), 0) % PALETTE.length];
export const initials = (name) => name.replace(/\(.*?\)/g, "").trim().split(/\s+/).slice(0, 2).map((w) => w[0]).join("").toUpperCase();
