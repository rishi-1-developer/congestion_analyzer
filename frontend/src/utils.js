export function severityColor(sev) {
  if (sev === "RED") return "#d10000";
  if (sev === "YELLOW") return "#f6c400";
  return "#0aa84f";
}

export function formatIso(iso) {
  if (!iso) return "-";
  try {
    const d = new Date(iso);
    return d.toLocaleString();
  } catch {
    return String(iso);
  }
}

export function clamp(n, a, b) {
  return Math.max(a, Math.min(b, n));
}
