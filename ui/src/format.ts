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
/** Short date for narrow columns: "5 Dec" this year, "5 Dec 24" otherwise. */
export const fmtShortDate = (iso: string | null | undefined) => {
  if (!iso) return "—";
  const d = new Date(iso.slice(0, 10) + "T00:00:00");
  if (isNaN(d.getTime())) return iso.slice(0, 10);
  const m = d.toLocaleString("en-GB", { month: "short" });
  return d.getFullYear() === new Date().getFullYear() ? `${d.getDate()} ${m}` : `${d.getDate()} ${m} ${String(d.getFullYear()).slice(2)}`;
};

export const fmtBpm = (b: number | null) => (b == null ? "" : Number.isInteger(b) ? `${b}` : b.toFixed(1));

const CAM_MINOR: Record<number, string> = { 1: "G#m", 2: "Ebm", 3: "Bbm", 4: "Fm", 5: "Cm", 6: "Gm", 7: "Dm", 8: "Am", 9: "Em", 10: "Bm", 11: "F#m", 12: "C#m" };
const CAM_MAJOR: Record<number, string> = { 1: "B", 2: "F#", 3: "Db", 4: "Ab", 5: "Eb", 6: "Bb", 7: "F", 8: "C", 9: "G", 10: "D", 11: "A", 12: "E" };
export const keyName = (cam: string | null | undefined) => {
  if (!cam) return "";
  const n = parseInt(cam, 10);
  return cam.endsWith("A") ? CAM_MINOR[n] : CAM_MAJOR[n];
};
export const fmtTime = (s: number) => `${Math.floor(s / 60)}:${Math.floor(s % 60).toString().padStart(2, "0")}`;
export const pct = (x: number | null | undefined) => (x == null ? "—" : `${Math.round(x * 100)}%`);
