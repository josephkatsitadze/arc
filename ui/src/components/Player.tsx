import { useEffect, useSyncExternalStore } from "react";
import { artworkUrl, audioUrl, ENGINE } from "../api";
import { fmtTime } from "../format";

/** One shared audio element for previewing tracks from lists: starting a track stops the previous one.
 *  The original file is streamed read-only from the engine, exactly as Track DNA plays it. */
export interface PlayTrack { id: number; title: string | null; artist: string | null; artwork_id: number | null; duration?: number | null }

interface State { track: PlayTrack | null; playing: boolean; time: number; duration: number; error: string | null }

let state: State = { track: null, playing: false, time: 0, duration: 0, error: null };
const subs = new Set<() => void>();
const set = (p: Partial<State>) => { state = { ...state, ...p }; subs.forEach((f) => f()); };
let el: HTMLAudioElement | null = null;

function audio(): HTMLAudioElement {
  if (el) return el;
  el = new Audio();
  el.preload = "auto";
  el.addEventListener("play", () => set({ playing: true, error: null }));
  el.addEventListener("pause", () => set({ playing: false }));
  el.addEventListener("ended", () => set({ playing: false }));
  el.addEventListener("timeupdate", () => set({ time: el!.currentTime }));
  el.addEventListener("loadedmetadata", () => set({ duration: el!.duration }));
  el.addEventListener("error", () => {
    set({ playing: false, error: "This file could not be played." });
    const msg = `preview error ${el!.error?.code} ${el!.error?.message ?? ""} track ${state.track?.id}`;
    fetch(`${ENGINE}/client-log`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ message: msg }) }).catch(() => {});
  });
  return el;
}

export const player = {
  toggle(t: PlayTrack) {
    const a = audio();
    if (state.track?.id === t.id) {
      if (a.paused) a.play().catch(() => {}); else a.pause();
      return;
    }
    a.src = audioUrl(t.id);
    set({ track: t, time: 0, duration: t.duration ?? 0, error: null });
    a.play().catch(() => {});
  },
  seek(s: number) { const a = audio(); a.currentTime = Math.max(0, Math.min(s, state.duration || s)); },
  skip(d: number) { this.seek(audio().currentTime + d); },
  stop() { if (el) { el.pause(); el.removeAttribute("src"); el.load(); } set({ track: null, playing: false, time: 0, duration: 0, error: null }); },
};

export function usePlayer(): State {
  return useSyncExternalStore((f) => { subs.add(f); return () => { subs.delete(f); }; }, () => state);
}

/** Artwork cell that doubles as the play button. */
export function PlayCell({ t }: { t: PlayTrack }) {
  const p = usePlayer();
  const current = p.track?.id === t.id;
  const label = current && p.playing ? `Pause ${t.title ?? "track"}` : `Play ${t.title ?? "track"}`;
  return (
    <button className={"playcell" + (current ? " current" : "") + (current && p.playing ? " playing" : "")} aria-label={label} title={label}
      onClick={(e) => { e.stopPropagation(); player.toggle(t); }} onDoubleClick={(e) => e.stopPropagation()}>
      {t.artwork_id ? <img src={artworkUrl(t.artwork_id)!} alt="" loading="lazy" /> : <span className="noart" />}
      <span className="playglyph">{current && p.playing ? "❚❚" : "▶"}</span>
    </button>
  );
}

/** Labelled play/pause button (e.g. in the selection bar). */
export function PlayButton({ t }: { t: PlayTrack }) {
  const p = usePlayer();
  const on = p.track?.id === t.id && p.playing;
  return <button className="btn small primary" onClick={() => player.toggle(t)} title="Space">{on ? "❚❚ Pause" : "▶ Play"}</button>;
}

/** Now-playing bar. Playback stops when the screen is left (inactive or unmounted).
 *  Space toggles the loaded track, or plays `fallback` (the selected row) when nothing is loaded. */
export function NowPlaying({ onOpenDna, active = true, fallback }: { onOpenDna?: (id: number) => void; active?: boolean; fallback?: PlayTrack | null }) {
  const p = usePlayer();
  useEffect(() => () => player.stop(), []);
  useEffect(() => { if (!active) player.stop(); }, [active]);
  useEffect(() => {
    if (!active) return;
    const k = (e: KeyboardEvent) => {
      if (e.target instanceof Element && e.target.closest("input, textarea, select, button")) return;
      const t = state.track ?? fallback;
      if (!t) return;
      if (e.code === "Space") { e.preventDefault(); player.toggle(t); }
      else if (state.track && e.key === "ArrowRight" && e.shiftKey) { e.preventDefault(); player.skip(30); }
      else if (state.track && e.key === "ArrowLeft" && e.shiftKey) { e.preventDefault(); player.skip(-30); }
    };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [active, fallback]);
  if (!p.track) return null;
  const t = p.track;
  return (
    <div className="nowplaying">
      <PlayCell t={t} />
      <span className="np-title ell">
        <button className="link strong ell" onClick={() => onOpenDna?.(t.id)} title="Open Track DNA">{t.title}</button>
        <span className="dim ell">{t.artist}</span>
      </span>
      <button className="link small" onClick={() => player.skip(-30)} title="Back 30 s (⇧←)">−30s</button>
      <span className="mono small">{fmtTime(p.time)}</span>
      <input type="range" className="np-seek" min={0} max={p.duration || 0} step={0.1} value={Math.min(p.time, p.duration || 0)}
        aria-label="Position" onChange={(e) => player.seek(Number(e.target.value))} />
      <span className="mono small faint">{fmtTime(p.duration)}</span>
      <button className="link small" onClick={() => player.skip(30)} title="Forward 30 s (⇧→)">+30s</button>
      {p.error && <span className="err small">{p.error}</span>}
      <span className="faint small">space play/pause</span>
      <button className="link small" onClick={() => player.stop()} aria-label="Stop and close player">✕</button>
    </div>
  );
}
