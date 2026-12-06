import { RefObject, useEffect, useMemo, useRef, useState } from "react";
import { api, CueState, HotCue, Snap, TrackDNA } from "../api";
import { fmtTime } from "../format";
import { decode } from "./Timeline";
import { C, WAVE } from "../theme";

const STRIP_H = 96;
const HALF_BEATS = 16; // the zoom strip shows 4 bars either side of the playhead

function fmtCue(t: number) {
  const m = Math.floor(t / 60);
  const s = t - m * 60;
  return `${m}:${s.toFixed(3).padStart(6, "0")}`;
}

function nearestIdx(beats: number[], t: number) {
  let lo = 0, hi = beats.length - 1;
  if (hi < 0) return -1;
  while (hi - lo > 1) {
    const m = (lo + hi) >> 1;
    if (beats[m] < t) lo = m; else hi = m;
  }
  return Math.abs(beats[lo] - t) <= Math.abs(beats[hi] - t) ? lo : hi;
}

/** Zoomed waveform around the playhead with the snap grid, your hot cues and Rekordbox's cues. */
function ZoomStrip({ dna, st, audio, selected }: { dna: TrackDNA; st: CueState; audio: RefObject<HTMLAudioElement | null>; selected: number | null }) {
  const wrap = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [w, setW] = useState(900);
  const wave = useMemo(
    () => (dna.waveform ? { low: decode(dna.waveform.low), mid: decode(dna.waveform.mid), high: decode(dna.waveform.high), fps: dna.waveform.fps } : null),
    [dna.waveform],
  );
  const period = st.grid.bpm ? 60 / st.grid.bpm : 0.5;
  const half = HALF_BEATS * period;

  useEffect(() => {
    if (!wrap.current) return;
    const ro = new ResizeObserver(([e]) => setW(Math.max(300, Math.floor(e.contentRect.width))));
    ro.observe(wrap.current);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    const c = canvas.current;
    if (!c) return;
    const dpr = window.devicePixelRatio || 1;
    c.width = w * dpr;
    c.height = STRIP_H * dpr;
    const g = c.getContext("2d")!;
    let raf = 0;
    let last = -1;
    const draw = () => {
      const tc = audio.current?.currentTime ?? 0;
      if (tc !== last) {
        last = tc;
        g.setTransform(dpr, 0, 0, dpr, 0, 0);
        g.clearRect(0, 0, w, STRIP_H);
        const pps = w / (2 * half);
        const X = (t: number) => w / 2 + (t - tc) * pps;
        const top = 14, wh = STRIP_H - top - 4, mid = top + wh / 2;
        g.fillStyle = C.canvas;
        g.fillRect(0, top, w, wh);
        // beat grid used for snapping
        const { beats, down } = st.grid;
        let i0 = nearestIdx(beats, tc - half);
        if (i0 < 0) i0 = 0;
        g.font = "9px 'SF Mono', ui-monospace, monospace";
        for (let i = i0; i < beats.length && beats[i] <= tc + half; i++) {
          const x = Math.round(X(beats[i])) + 0.5;
          const isDown = down[i] === 1;
          g.strokeStyle = isDown ? "rgba(192,214,234,0.34)" : "rgba(192,214,234,0.10)";
          g.beginPath();
          g.moveTo(x, top);
          g.lineTo(x, top + wh);
          g.stroke();
        }
        // waveform
        if (wave) {
          const n = wave.low.length;
          const layers: [Uint8Array, string, number][] = [[wave.low, WAVE.low, 1.0], [wave.mid, WAVE.mid, 0.72], [wave.high, WAVE.high, 0.48]];
          for (const [arr, color, scale] of layers) {
            g.fillStyle = color;
            for (let px = 0; px < w; px++) {
              const t = tc + (px - w / 2) / pps;
              const k = Math.floor(t * wave.fps);
              if (k < 0 || k >= n) continue;
              const h = Math.pow(arr[k] / 255, 1.5) * (wh / 2 - 2) * scale;
              g.fillRect(px, mid - h, 1, h * 2);
            }
          }
        }
        // Rekordbox's own cues (from the import): grey ghosts
        g.setLineDash([3, 3]);
        for (const q of st.rekordbox) {
          if (Math.abs(q.start - tc) > half) continue;
          const x = Math.round(X(q.start)) + 0.5;
          g.strokeStyle = "rgba(200,200,200,0.45)";
          g.beginPath();
          g.moveTo(x, top);
          g.lineTo(x, top + wh);
          g.stroke();
          g.fillStyle = "rgba(200,200,200,0.6)";
          g.fillText(q.num != null && q.num >= 0 && q.kind.startsWith("hot") ? `rb ${"ABCDEFGH"[q.num]}` : "rb mem", x + 3, top + wh - 3);
        }
        g.setLineDash([]);
        // your hot cues
        g.font = "bold 10px 'SF Mono', ui-monospace, monospace";
        for (const h of st.hot) {
          if (Math.abs(h.start - tc) > half + 1) continue;
          const x = Math.round(X(h.start)) + 0.5;
          const col = h.color ?? "#28e214";
          g.strokeStyle = col;
          g.lineWidth = h.num === selected ? 2 : 1;
          g.beginPath();
          g.moveTo(x, 0);
          g.lineTo(x, top + wh);
          g.stroke();
          g.lineWidth = 1;
          g.fillStyle = col;
          g.fillRect(x - 0.5, 0, 13, 13);
          g.fillStyle = C.midnight;
          g.fillText(h.pad, x + 3, 10);
          if (h.name) {
            g.fillStyle = col;
            g.fillText(h.name, x + 16, 10);
          }
        }
        // playhead in the centre
        g.fillStyle = C.cheviot;
        g.fillRect(Math.round(w / 2) - 1, top - 2, 2, wh + 4);
        g.beginPath();
        g.moveTo(w / 2 - 5, top - 2);
        g.lineTo(w / 2 + 5, top - 2);
        g.lineTo(w / 2, top + 4);
        g.fill();
      }
      raf = requestAnimationFrame(draw);
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [w, st, wave, half, audio, selected]);

  return (
    <div className="zoomstrip" ref={wrap}>
      <canvas
        ref={canvas}
        style={{ width: w, height: STRIP_H }}
        title="Click to move the playhead. Bright lines are downbeats (bar 1 of 4)."
        onClick={(e) => {
          const a = audio.current;
          if (!a) return;
          const t = a.currentTime + ((e.nativeEvent.offsetX - w / 2) / w) * 2 * half;
          a.currentTime = Math.max(0, Math.min(t, dna.analysis.duration - 0.01));
        }}
      />
    </div>
  );
}

export default function HotCues({ trackId, dna, audio, st, setSt }: {
  trackId: number; dna: TrackDNA; audio: RefObject<HTMLAudioElement | null>; st: CueState | null; setSt: (s: CueState) => void;
}) {
  const [snap, setSnap] = useState<Snap>("beat");
  const [sel, setSel] = useState<number | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [warns, setWarns] = useState<string[]>([]);
  const [name, setName] = useState("");

  const byNum = useMemo(() => new Map((st?.hot ?? []).map((h) => [h.num, h])), [st]);
  const cur = sel != null ? byNum.get(sel) ?? null : null;
  useEffect(() => setName(cur?.name ?? ""), [cur?.num, cur?.name]);
  useEffect(() => { setSel(null); setMsg(null); setErr(null); setWarns([]); }, [trackId]);

  const auto = async (mode: "fill" | "redo") => {
    const r = await run(api.autoCues(trackId, mode));
    if (!r) return;
    setWarns(r.warnings ?? []);
    const n = r.placed ?? 0;
    setMsg(n
      ? `Placed ${n} automatic cue${n === 1 ? "" : "s"} from the structure analysis${r.skipped ? `; ${r.skipped} more did not fit in the free pads` : ""}. Click a pad to see why it is there. Moving, renaming or recolouring one makes it yours.`
      : mode === "fill" && (st?.hot.length ?? 0) >= 8 ? "All 8 pads are taken; nothing placed." : "No new points to place: your cues already cover them.");
    if (n) setSel(null);
  };

  const run = async (p: Promise<CueState>) => {
    try {
      const s = await p;
      setSt(s);
      setErr(null);
      return s;
    } catch (e) {
      setErr((e as Error).message);
      return null;
    }
  };
  const now = () => audio.current?.currentTime ?? 0;
  const jump = (t: number, play = true) => {
    const a = audio.current;
    if (!a) return;
    a.currentTime = t;
    if (play) a.play();
  };
  const setAt = async (num: number, t: number, s: Snap = snap) => {
    const r = await run(api.setCue(trackId, num, { start: t, snap: s }));
    if (r) setSel(num);
  };
  const press = (num: number) => {
    const h = byNum.get(num);
    if (h) { setSel(num); jump(h.start); } else setAt(num, now());
  };
  const nudge = (h: HotCue, beats: number) => {
    const b = st?.grid.beats ?? [];
    if (snap === "off" || b.length === 0) {
      run(api.setCue(trackId, h.num, { start: h.start + Math.sign(beats) * (Math.abs(beats) >= 4 ? 0.1 : 0.01), snap: "off" }));
      return;
    }
    const i = nearestIdx(b, h.start);
    const j = Math.max(0, Math.min(b.length - 1, i + beats));
    run(api.setCue(trackId, h.num, { start: b[j], snap: "beat" }));
  };

  // keys: 1-8 jump to a pad (or set it if empty); Shift+1-8 (re)set a pad at the playhead
  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      const tg = e.target as HTMLElement;
      if (tg && (tg.tagName === "INPUT" || tg.tagName === "TEXTAREA" || tg.tagName === "SELECT")) return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const m = /^Digit([1-8])$/.exec(e.code);
      if (!m) return;
      e.preventDefault();
      const num = Number(m[1]) - 1;
      if (e.shiftKey) setAt(num, now()); else press(num);
    };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  });

  if (!st) return <section className="panel hotcues"><p className="faint small">Loading hot cues…</p></section>;
  const rbHot = st.rekordbox.filter((q) => q.kind.startsWith("hot"));
  const nAuto = st.hot.filter((h) => h.auto).length;
  const gridLabel = st.grid.source === "rekordbox" ? "Rekordbox's grid" : st.grid.source === "ours" ? "our analysed grid" : "no grid";

  return (
    <section className="panel hotcues">
      <div className="panel-head">
        <h2>Hot cues</h2>
        <span className="faint small">
          snapping to {gridLabel}{st.grid.bpm ? ` · ${st.grid.bpm.toFixed(2)} BPM` : ""}
          {st.grid.source === "ours" && <span title="Import your Rekordbox library (Export screen) so cues land on the grid the players use."> · ⓘ</span>}
        </span>
        <span className="grow" />
        <span className="seg" title="Where a new or moved cue lands">
          {(["beat", "bar", "off"] as Snap[]).map((s) => (
            <button key={s} className={snap === s ? "on" : ""} onClick={() => setSnap(s)}>{s === "off" ? "free" : s}</button>
          ))}
        </span>
        <button className="btn small" disabled={st.hot.length >= 8}
          title="Put cues at the intro, drops, breakdowns, build-ups, the kick coming in, the mix-out point and the outro, in empty pads only. Your own cues are never moved."
          onClick={() => auto("fill")}>Auto cues</button>
        {nAuto > 0 && (
          <button className="btn small ghost" title="Replace the automatic cues (for example after re-analysing). Cues you placed or edited stay."
            onClick={() => auto("redo")}>Redo auto</button>
        )}
        {rbHot.length > 0 && (
          <button className="btn small" title="Copy the hot cues Rekordbox has for this track into empty pads"
            onClick={async () => {
              const r = await run(api.cuesFromRekordbox(trackId));
              if (r) setMsg(r.copied ? `Copied ${r.copied} hot cue${r.copied === 1 ? "" : "s"} from Rekordbox.` : "No empty pads matched Rekordbox's cues; nothing copied.");
            }}>Copy {rbHot.length} from Rekordbox</button>
        )}
      </div>

      <ZoomStrip dna={dna} st={st} audio={audio} selected={sel} />

      <div className="pads">
        {Array.from(st.pads).map((letter, num) => {
          const h = byNum.get(num);
          return (
            <button key={letter} className={"pad" + (h ? " set" : "") + (sel === num ? " sel" : "")}
              style={h ? { borderColor: h.color ?? undefined, ["--pad" as string]: h.color ?? "#28e214" } : undefined}
              title={h ? `Jump to ${letter} and play (key ${num + 1})${h.auto && h.note ? `\nAutomatic: ${h.note}` : ""}` : `Set ${letter} at the playhead (key ${num + 1})`}
              onClick={() => press(num)}>
              <span className="pad-l">{letter}</span>
              {h?.auto ? <span className="pad-auto">auto</span> : null}
              {h ? <><span className="pad-t mono">{fmtTime(h.start)}</span><span className="pad-n">{h.name ?? ""}</span></>
                : <span className="pad-t faint">set</span>}
            </button>
          );
        })}
      </div>

      {cur ? (
        <div className="cue-edit">
          <span className="strong">{cur.pad}</span>
          <span className="mono small">{fmtCue(cur.start)}</span>
          <span className="faint small">{cur.grid === "off" ? "free" : cur.grid === "rekordbox" ? "on Rekordbox's grid" : "on our grid"}{cur.auto ? " · automatic" : ""}</span>
          <input className="cue-name" placeholder="name (optional)" value={name} maxLength={40}
            onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }}
            onBlur={() => name !== (cur.name ?? "") && run(api.setCue(trackId, cur.num, { start: cur.start, name, snap: "off" }))} />
          <span className="swatches">
            {Object.entries(st.palette).map(([n, hex]) => (
              <button key={n} className={"swatch-b" + (cur.color === hex ? " on" : "")} style={{ background: hex }} title={n}
                onClick={() => run(api.setCue(trackId, cur.num, { start: cur.start, color: n, snap: "off" }))} />
            ))}
          </span>
          <span className="seg">
            <button onClick={() => nudge(cur, -4)} title={snap === "off" ? "−100 ms" : "−1 bar"}>{snap === "off" ? "−100ms" : "−bar"}</button>
            <button onClick={() => nudge(cur, -1)} title={snap === "off" ? "−10 ms" : "−1 beat"}>{snap === "off" ? "−10" : "−beat"}</button>
            <button onClick={() => nudge(cur, 1)} title={snap === "off" ? "+10 ms" : "+1 beat"}>{snap === "off" ? "+10" : "+beat"}</button>
            <button onClick={() => nudge(cur, 4)} title={snap === "off" ? "+100 ms" : "+1 bar"}>{snap === "off" ? "+100ms" : "+bar"}</button>
          </span>
          <button className="btn small" onClick={() => setAt(cur.num, now())} title={`Move ${cur.pad} to the playhead (Shift+${cur.num + 1})`}>Move to playhead</button>
          <button className="btn small" onClick={() => jump(cur.start, false)}>Cue</button>
          <button className="btn small danger" onClick={async () => { await run(api.deleteCue(trackId, cur.num)); setSel(null); }}>Delete</button>
          {cur.note && <span className="cue-why">{cur.auto ? "Placed automatically: " : "Originally placed automatically: "}{cur.note}. From the structure analysis, which is a heuristic: check it by ear.</span>}
        </div>
      ) : (
        <p className="faint small">Click an empty pad (or press 1–8) to drop a cue at the playhead; it snaps to the nearest {snap === "off" ? "point (no snap)" : snap}. Click a set pad to jump there. Shift+1–8 moves a pad to the playhead.</p>
      )}
      {err && <div className="err small">{err}</div>}
      {msg && <div className="faint small">{msg}</div>}
      {warns.map((w) => <div key={w} className="warn-t small cue-warn">{w}</div>)}
      <p className="faint small">
        Saved in ARC only; your music files are not touched. They go to Rekordbox through Rekordbox &amp; USB → Rekordbox XML.
        Dashed grey lines are the cues Rekordbox already has{st.in_rekordbox ? "" : " (none: this track is not in the Rekordbox import)"}.
      </p>
    </section>
  );
}
