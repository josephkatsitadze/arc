/** Colours for canvas and SVG drawing, from the app palette (CSS can't reach a <canvas>). */
export const C = {
  midnight: "#002233", neptune: "#11425d", cheviot: "#f6f2e8", mist: "#c5c0c9", sky: "#c0d6ea", lime: "#ddff55",
  canvas: "#001a28", grid: "#0f3d57", ok: "#8fe3be", warn: "#f4c35a", err: "#ff8a78",
};
/** Three-band waveform: lows deep blue, mids sky, highs cream. Lime stays for accents and curves. */
export const WAVE = { low: "#3f86b8", mid: C.sky, high: C.cheviot };
/** Categorical colours for the style map, distinct on Midnight Dreams. */
export const CATEGORIES = [C.lime, C.sky, "#f4c35a", "#ff8a78", "#b9a6ff", "#6fd3c6", C.cheviot, "#f28fb1", "#7fa8ff", "#a3b86c"];
export const rgba = (hex: string, a: number) => {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${n >> 16},${(n >> 8) & 255},${n & 255},${a})`;
};
