import { useEffect, useMemo, useRef, useState } from "react";
import { HotCue, TrackDNA } from "../api";
import { fmtTime } from "../format";
import { C, WAVE } from "../theme";

export const SECTION_COLORS: Record<string, string> = {
  intro: "#1d4e6b",
  groove: "#2b5f7e",
  build: "#6f7f3a",
  drop: "#b5d14a",
  peak: C.lime,
  breakdown: "#4d5f80",
  outro: "#1d4e6b",
};

const H = { sections: 20, wave: 132, gap: 6, curves: 74, kick: 8, voice: 8 };
const TOTAL = H.sections + H.wave + H.gap + H.curves + H.gap + H.kick + 3 + H.voice + 14;

export function decode(b64: string): Uint8Array {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

export default function Timeline({ dna, time, onSeek, voice, hotCues }: { dna: TrackDNA; time: number; onSeek: (t: number) => void; voice?: { hop_s: number; values: number[] } | null; hotCues?: HotCue[] }) {
  const wrap = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [w, setW] = useState(900);
  const [hover, setHover] = useState<{ x: number; t: number } | null>(null);
  const duration = dna.analysis.duration;

  const wave = useMemo(
    () => (dna.waveform ? { low: decode(dna.waveform.low), mid: decode(dna.waveform.mid), high: decode(dna.waveform.high), fps: dna.waveform.fps } : null),
    [dna.waveform],
  );

  useEffect(() => {
    if (!wrap.current) return;
    const ro = new ResizeObserver(([e]) => setW(Math.max(300, Math.floor(e.contentRect.width))));
    ro.observe(wrap.current);
    return () => ro.disconnect();
  }, []);

  // static layer
  useEffect(() => {
    const c = canvas.current;
    if (!c) return;
    const dpr = window.devicePixelRatio || 1;
    c.width = w * dpr;
    c.height = TOTAL * dpr;
    const g = c.getContext("2d")!;
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, w, TOTAL);
    const X = (t: number) => (t / duration) * w;
    const yWave = H.sections + 4;
    const mid = yWave + H.wave / 2;

    // sections
    for (const s of dna.segments) {
      g.fillStyle = SECTION_COLORS[s.label] ?? "#333";
      g.fillRect(X(s.start), 0, Math.max(1, X(s.end) - X(s.start) - 1), H.sections - 4);
      if (X(s.end) - X(s.start) > 46) {
        g.fillStyle = s.label === "peak" || s.label === "drop" ? C.midnight : C.cheviot;
        g.font = "10px 'SF Mono', ui-monospace, monospace";
        g.fillText(s.label.toUpperCase(), X(s.start) + 5, 11);
      }
    }

    // phrase grid (8 bars) and 32-bar markers with numbers
    const bars = dna.curves?.bar_t ?? [];
    g.font = "9px 'SF Mono', ui-monospace, monospace";
    for (let i = 0; i < bars.length; i += 8) {
      const x = Math.round(X(bars[i])) + 0.5;
      const strong = i % 32 === 0;
      g.strokeStyle = strong ? "rgba(192,214,234,0.22)" : "rgba(192,214,234,0.08)";
      g.beginPath();
      g.moveTo(x, yWave);
      g.lineTo(x, TOTAL - 12);
      g.stroke();
      if (strong) {
        g.fillStyle = "#7590a6";
        g.fillText(String(i + 1), x + 3, TOTAL - 2);
      }
    }

    // waveform: three bands drawn from the centre line
    if (wave) {
      const n = wave.low.length;
      const layers: [Uint8Array, string, number][] = [
        [wave.low, WAVE.low, 1.0],
        [wave.mid, WAVE.mid, 0.72],
        [wave.high, WAVE.high, 0.48],
      ];
      for (const [arr, color, scale] of layers) {
        g.fillStyle = color;
        for (let px = 0; px < w; px++) {
          const a = Math.floor((px / w) * n);
          const b = Math.max(a + 1, Math.floor(((px + 1) / w) * n));
          let m = 0;
          for (let i = a; i < b && i < n; i++) if (arr[i] > m) m = arr[i];
          // stored with gamma 0.6; undo most of it so loud masters keep visible dynamics
          const h = Math.pow(m / 255, 1.5) * (H.wave / 2) * scale;
          g.fillRect(px, mid - h, 1, h * 2);
        }
      }
    }

    // curves 1-10
    const yC = yWave + H.wave + H.gap;
    g.fillStyle = C.canvas;
    g.fillRect(0, yC, w, H.curves);
    g.strokeStyle = "rgba(192,214,234,0.07)";
    for (const v of [2.5, 5, 7.5]) {
      const y = yC + H.curves - ((v - 1) / 9) * H.curves + 0.5;
      g.beginPath();
      g.moveTo(0, y);
      g.lineTo(w, y);
      g.stroke();
    }
    const curve = (vals: number[] | undefined, color: string, dash: number[]) => {
      if (!vals || !bars.length) return;
      g.strokeStyle = color;
      g.lineWidth = 1.6;
      g.setLineDash(dash);
      g.beginPath();
      vals.forEach((v, i) => {
        const x = X(bars[i] + (bars[1] - bars[0]) / 2);
        const y = yC + H.curves - ((v - 1) / 9) * (H.curves - 4) - 2;
        i ? g.lineTo(x, y) : g.moveTo(x, y);
      });
      g.stroke();
      g.setLineDash([]);
      g.lineWidth = 1;
    };
    curve(dna.curves?.drive, C.lime, [4, 3]);
    curve(dna.curves?.energy, C.cheviot, []);

    // kick lane
    const yK = yC + H.curves + H.gap;
    const kick = dna.curves?.kick ?? [];
    kick.forEach((k, i) => {
      const x0 = X(bars[i]);
      const x1 = i + 1 < bars.length ? X(bars[i + 1]) : X(duration);
      g.fillStyle = `rgba(246,242,232,${0.08 + 0.72 * k})`;
      g.fillRect(x0, yK, Math.max(1, x1 - x0 - 0.5), H.kick);
    });

    // vocal presence lane (model estimate)
    const yV = yK + H.kick + 3;
    if (voice) {
      voice.values.forEach((v, i) => {
        if (v < 0.5) return;
        g.fillStyle = `rgba(185,166,255,${0.25 + 0.6 * v})`;
        g.fillRect(X(i * voice.hop_s), yV, Math.max(1, X(voice.hop_s) - 0.5), H.voice);
      });
    }

    // cues
    for (const cue of dna.cues) {
      const x = Math.round(X(cue.time)) + 0.5;
      g.strokeStyle = cue.kind === "mix_in" ? C.ok : C.warn;
      g.beginPath();
      g.moveTo(x, H.sections - 2);
      g.lineTo(x, yWave + H.wave);
      g.stroke();
      g.fillStyle = g.strokeStyle;
      g.beginPath();
      if (cue.kind === "mix_in") {
        g.moveTo(x, H.sections - 2);
        g.lineTo(x + 6, H.sections + 2);
        g.lineTo(x, H.sections + 6);
      } else {
        g.moveTo(x, H.sections - 2);
        g.lineTo(x - 6, H.sections + 2);
        g.lineTo(x, H.sections + 6);
      }
      g.fill();
    }

    // your hot cues: a coloured flag with the pad letter under the waveform
    g.font = "bold 9px 'SF Mono', ui-monospace, monospace";
    for (const h of hotCues ?? []) {
      const x = Math.round(X(h.start)) + 0.5;
      const col = h.color ?? "#28e214";
      g.strokeStyle = col;
      g.beginPath();
      g.moveTo(x, yWave);
      g.lineTo(x, yWave + H.wave);
      g.stroke();
      g.fillStyle = col;
      g.fillRect(x - 0.5, yWave + H.wave - 12, 11, 12);
      g.fillStyle = C.midnight;
      g.fillText(h.pad, x + 2, yWave + H.wave - 3);
    }
  }, [dna, wave, w, duration, voice, hotCues]);

  const px = (time / duration) * w;
  const barAt = (t: number) => {
    const b = dna.curves?.bar_t ?? [];
    let i = 0;
    while (i + 1 < b.length && b[i + 1] <= t) i++;
    return i;
  };
  const hb = hover ? barAt(hover.t) : 0;

  return (
    <div className="timeline" ref={wrap}>
      <div className="timeline-canvas">
        <canvas
          ref={canvas}
          style={{ width: w, height: TOTAL }}
          onMouseMove={(e) => {
            const x = e.nativeEvent.offsetX;
            setHover({ x, t: (x / w) * duration });
          }}
          onMouseLeave={() => setHover(null)}
          onClick={(e) => onSeek((e.nativeEvent.offsetX / w) * duration)}
        />
        <div className="playhead" style={{ left: px, height: TOTAL - 12 }} />
        {hover && (
          <div className="tl-hover mono" style={{ left: Math.min(hover.x + 8, w - 170) }}>
            {fmtTime(hover.t)} · bar {hb + 1}
            {dna.curves?.energy && <> · E {dna.curves.energy[hb]?.toFixed(1)}</>}
            {dna.curves?.drive && <> · D {dna.curves.drive[hb]?.toFixed(1)}</>}
            {dna.curves?.kick && <> · kick {Math.round((dna.curves.kick[hb] ?? 0) * 4)}/4</>}
          </div>
        )}
      </div>
      <div className="tl-legend mono">
        <span><i style={{ background: WAVE.low }} />low</span>
        <span><i style={{ background: WAVE.mid }} />mid</span>
        <span><i style={{ background: WAVE.high }} />high</span>
        <span><i className="line" />energy</span>
        <span><i className="line dash" />drive</span>
        <span><i style={{ background: "rgba(246,242,232,.8)" }} />kick per bar</span>
        {voice && <span><i style={{ background: "rgba(185,166,255,.8)" }} />voice (model)</span>}
        <span><i style={{ background: C.ok }} />mix in</span>
        <span><i style={{ background: C.warn }} />mix out</span>
        {hotCues && hotCues.length > 0 && <span><i style={{ background: "#28e214" }} />hot cues A–H</span>}
        <span className="faint">grid: 8-bar phrases from estimated downbeat · bar numbers every 32</span>
      </div>
    </div>
  );
}
