export const fmtDuration = (s: number | null | undefined) => {
  if (s == null) return "—";
  const m = Math.floor(s / 60);
  const sec = Math.floor(s % 60);
  return `${m}:${sec.toString().padStart(2, "0")}`;
};

export const fmtHours = (s: number) => {
  const h = Math.floor(s / 3600);
  const m = Math.round((s % 3600) / 60);
  return `${h}h ${m.toString().padStart(2, "0")}m`;
};

export const fmtBytes = (b: number) => {
  if (b >= 1e9) return (b / 1e9).toFixed(1) + " GB";
  if (b >= 1e6) return (b / 1e6).toFixed(1) + " MB";
  return Math.round(b / 1e3) + " KB";
};

export const fmtRate = (sr: number | null, bd: number | null) => {
  if (!sr) return "—";
  const k = sr % 1000 === 0 ? `${sr / 1000}` : (sr / 1000).toFixed(1);
  return bd ? `${bd}/${k}` : `${k}k`;
};

export const fmtDate = (iso: string | null | undefined) => (iso ? iso.slice(0, 10) : "—");

export const fmtBpm = (b: number | null) => (b == null ? "" : Number.isInteger(b) ? `${b}` : b.toFixed(1));
