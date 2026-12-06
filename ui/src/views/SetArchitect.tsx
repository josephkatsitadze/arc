import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, Brief, Candidate, CurveName, DJSet, Facets, Finding, Pt, Recommendation, SetOptions, SetSummary, SetTrack, Slot, Stage } from "../api";
import { NowPlaying, PlayCell } from "../components/Player";
import { C } from "../theme";

const CURVE_COLORS: Record<CurveName, string> = { energy: C.cheviot, drive: C.lime, intensity: "#b9a6ff", bpm: C.sky };
const CURVE_LABELS: Record<CurveName, string> = { energy: "energy", drive: "drive", intensity: "emotional intensity", bpm: "BPM" };
const KEY_OK = new Set(["same", "relative", "fifth"]);
const fmtMin = (m: number) => `${Math.floor(m / 60)}:${String(Math.round(m % 60)).padStart(2, "0")}`;
const DRAG_TRACK = "application/x-djint-track";
const DRAG_SLOT = "application/x-djint-slot";

export default function SetArchitect({ active = true, onOpenDna, onOpenTransition }: {
  active?: boolean; onOpenDna: (id: number) => void; onOpenTransition?: (a: number, b: number, setId: number) => void;
}) {
  const [opts, setOpts] = useState<SetOptions | null>(null);
  const [facets, setFacets] = useState<Facets | null>(null);
  const [list, setList] = useState<SetSummary[]>([]);
  const [set, setSet] = useState<DJSet | null>(null);
  const [slot, setSlot] = useState<number | null>(null);
  const [rec, setRec] = useState<Recommendation | null>(null);
  const [recBusy, setRecBusy] = useState(false);
  const [side, setSide] = useState<"recs" | "analysis">("recs");
  const [highlight, setHighlight] = useState<number[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [newOpen, setNewOpen] = useState(false);

  const refreshList = () => api.sets().then(setList);
  useEffect(() => {
    api.setOptions().then(setOpts);
    api.facets().then(setFacets).catch(() => {});
    api.sets().then((l) => { setList(l); if (l.length) api.getSet(l[0].id).then(setSet); else setNewOpen(true); });
  }, []);

  const run = useCallback(async (p: Promise<DJSet>) => {
    try { const s = await p; setSet(s); setErr(null); refreshList(); return s; } catch (e) { setErr((e as Error).message); return null; }
  }, []);

  // recommendations follow the selected slot (and any change to the set)
  useEffect(() => {
    if (!set || slot == null || slot >= set.slots.length) { setRec(null); return; }
    let alive = true;
    setRecBusy(true);
    api.recommend(set.id, slot, 10).then((r) => { if (alive) setRec(r); }).catch((e) => alive && setErr(e.message)).finally(() => alive && setRecBusy(false));
    return () => { alive = false; };
  }, [set, slot]);

  const ids = set?.slots.map((s) => s.track_id) ?? [];
  const place = (trackId: number, at: number) => {
    if (!set) return;
    const next = [...ids];
    const from = next.indexOf(trackId);
    if (from >= 0) next[from] = next[at] ?? null; // moving within the set: swap
    next[at] = trackId;
    run(api.setSlots(set.id, next));
  };
  const move = (from: number, to: number) => {
    if (!set || from === to) return;
    const next = [...ids];
    const [x] = next.splice(from, 1);
    next.splice(to, 0, x);
    run(api.setSlots(set.id, next));
    setSlot(to);
  };
  const clear = (at: number) => { if (set) { const next = [...ids]; next[at] = null; run(api.setSlots(set.id, next)); } };
  const addSlot = () => set && run(api.setSlots(set.id, [...ids, null]));
  const removeSlot = (at: number) => { if (set && ids.length > 2) { const next = [...ids]; next.splice(at, 1); run(api.setSlots(set.id, next)); setSlot(null); } };
  const saveBrief = (patch: Partial<Brief>) => set && run(api.updateSet(set.id, { brief: { ...set.brief, ...patch } }));

  const create = async (preset: string) => {
    const label = opts?.presets.find((p) => p.id === preset)?.label ?? "Set";
    const s = await run(api.createSet(label, preset));
    if (s) { setNewOpen(false); setSlot(0); }
  };

  return (
    <div className="page architect">
      <div className="ar-top">
        <div>
          <h1 className="page-title">Set Architect</h1>
          <p className="page-sub">Describe the set, then fill it slot by slot. Every suggestion says why.</p>
        </div>
        <div className="ar-sets">
          <select value={set?.id ?? ""} onChange={(e) => api.getSet(Number(e.target.value)).then((s) => { setSet(s); setSlot(null); })} aria-label="Open set">
            {!set && <option value="">No set</option>}
            {list.map((s) => <option key={s.id} value={s.id}>{s.name} · {s.filled}/{s.slots}</option>)}
          </select>
          <button className="btn small" onClick={() => setNewOpen((o) => !o)}>+ New set</button>
          {set && <SetName set={set} onSave={(name) => run(api.updateSet(set.id, { name }))} />}
          {set && <button className="link small faint" onClick={async () => {
            if (!confirm(`Delete the set “${set.name}”? Your tracks are not affected.`)) return;
            await api.deleteSet(set.id); setSet(null); const l = await api.sets(); setList(l); if (l[0]) setSet(await api.getSet(l[0].id)); else setNewOpen(true);
          }}>delete set</button>}
        </div>
        {err && <div className="notice err small">{err}</div>}
      </div>

      {newOpen && opts && (
        <div className="ar-presets">
          <div className="faint small">Start from a preset. It only fills in the brief; every value and stage stays editable, and no tracks are chosen for you.</div>
          <div className="preset-grid">
            {opts.presets.map((p) => (
              <button key={p.id} className="preset" onClick={() => create(p.id)}>
                <span className="strong">{p.label}</span>
                <span className="faint small">{p.brief.duration_min} min · {p.brief.bpm_range[0]}–{p.brief.bpm_range[1]} BPM · peak {p.brief.peak_intensity}</span>
                <span className="dim small">{opts.structures[p.brief.structure]}{p.brief.atmosphere.length ? ` · ${p.brief.atmosphere.map((a) => opts.axes[a].toLowerCase()).join(", ")}` : ""}</span>
              </button>
            ))}
          </div>
        </div>
      )}

      {set && opts && (
        <div className="ar-body">
          <BriefPanel set={set} opts={opts} facets={facets} onSave={saveBrief} />
          <div className="ar-main">
            <Spine set={set} slot={slot} highlight={highlight} onSlot={setSlot} onPlace={place}
              onCurve={(name, pts) => run(api.updateSet(set.id, { curves: { [name]: pts } }))}
              onResetCurve={(name) => run(api.updateSet(set.id, { reset_curves: [name] }))} />
            <SlotStrip set={set} slot={slot} highlight={highlight} onSlot={setSlot} onPlace={place} onMove={move} onClear={clear}
              onRemoveSlot={removeSlot} onAddSlot={addSlot} onOpenDna={onOpenDna}
              onOpenTransition={onOpenTransition && ((a, b) => onOpenTransition(a, b, set.id))} />
            <NowPlaying active={active} onOpenDna={onOpenDna} />
          </div>
          <aside className="ar-side">
            <div className="seg">
              <button className={side === "recs" ? "on" : ""} onClick={() => setSide("recs")}>Recommendations</button>
              <button className={side === "analysis" ? "on" : ""} onClick={() => setSide("analysis")}>
                Analysis {set.analysis.findings.filter((f) => f.severity === "warn").length > 0 && <span className="badge warn">{set.analysis.findings.filter((f) => f.severity === "warn").length}</span>}
              </button>
            </div>
            {side === "recs" ? (
              <RecPanel set={set} slot={slot} rec={rec} busy={recBusy} onPlace={(id) => slot != null && place(id, slot)} onOpenDna={onOpenDna} />
            ) : (
              <AnalysisPanel set={set} onHighlight={setHighlight} onSlot={setSlot} />
            )}
          </aside>
        </div>
      )}
    </div>
  );
}

function SetName({ set, onSave }: { set: DJSet; onSave: (n: string) => void }) {
  const [v, setV] = useState(set.name);
  useEffect(() => setV(set.name), [set.id, set.name]);
  return <input className="ar-name" value={v} onChange={(e) => setV(e.target.value)} onBlur={() => v !== set.name && onSave(v)}
    onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()} aria-label="Set name" />;
}

// ------------------------------------------------------------------ brief ---
function Num({ value, onSave, min, max, step = 1, w = 54, label }: { value: number; onSave: (v: number) => void; min: number; max: number; step?: number; w?: number; label: string }) {
  const [v, setV] = useState(String(value));
  useEffect(() => setV(String(value)), [value]);
  const commit = (raw: string) => { const n = Number(raw); if (raw.trim() !== "" && !isNaN(n) && n >= min && n <= max && n !== value) onSave(n); else setV(String(value)); };
  return <input type="number" aria-label={label} style={{ width: w }} value={v} min={min} max={max} step={step}
    onChange={(e) => setV(e.target.value)} onBlur={(e) => commit(e.target.value)} onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()} />;
}

function BriefPanel({ set, opts, facets, onSave }: { set: DJSet; opts: SetOptions; facets: Facets | null; onSave: (p: Partial<Brief>) => void }) {
  const b = set.brief;
  const [notes, setNotes] = useState(b.narrative);
  useEffect(() => setNotes(b.narrative), [set.id, b.narrative]);
  const cycleAxis = (a: string) => {
    if (b.atmosphere.includes(a)) onSave({ atmosphere: b.atmosphere.filter((x) => x !== a), avoid: [...b.avoid, a] });
    else if (b.avoid.includes(a)) onSave({ avoid: b.avoid.filter((x) => x !== a) });
    else onSave({ atmosphere: [...b.atmosphere, a] });
  };
  const styleOpts = useMemo(() => {
    const s = new Set([...(facets?.styles ?? []).map((f) => f.value), ...b.styles]);
    return [...s];
  }, [facets, b.styles]);
  const setStage = (i: number, p: Partial<Stage>) => onSave({ stages: b.stages.map((s, k) => (k === i ? { ...s, ...p } : s)) });
  const moveStage = (i: number, d: number) => {
    const st = [...b.stages]; const j = i + d; if (j < 0 || j >= st.length) return;
    [st[i], st[j]] = [st[j], st[i]]; onSave({ stages: st });
  };
  return (
    <aside className="ar-brief">
      <div className="side-h">Brief</div>
      <div className="bgrid">
        <label>Duration</label><span><Num label="Duration in minutes" value={b.duration_min} min={10} max={720} onSave={(v) => onSave({ duration_min: v })} /> min</span>
        <label>Tracks</label><span><Num label="Number of tracks" value={b.target_tracks} min={2} max={200} onSave={(v) => onSave({ target_tracks: v })} /> <span className="faint small">≈ {(b.duration_min / b.target_tracks).toFixed(1)} min each</span></span>
        <label>BPM range</label><span><Num label="Lowest BPM" value={b.bpm_range[0]} min={60} max={200} onSave={(v) => onSave({ bpm_range: [v, b.bpm_range[1]] })} /> – <Num label="Highest BPM" value={b.bpm_range[1]} min={60} max={200} onSave={(v) => onSave({ bpm_range: [b.bpm_range[0], v] })} /></span>
        <label>BPM</label><span>start <Num label="Starting BPM" value={b.bpm_start} min={60} max={200} step={0.5} onSave={(v) => onSave({ bpm_start: v })} /> end <Num label="Ending BPM" value={b.bpm_end} min={60} max={200} step={0.5} onSave={(v) => onSave({ bpm_end: v })} /></span>
        <label>Energy</label><span>start <Num label="Starting energy" w={44} value={b.energy_start} min={1} max={10} step={0.5} onSave={(v) => onSave({ energy_start: v })} /> peak <Num label="Peak intensity" w={44} value={b.peak_intensity} min={1} max={10} step={0.5} onSave={(v) => onSave({ peak_intensity: v })} /> end <Num label="Ending energy" w={44} value={b.energy_end} min={1} max={10} step={0.5} onSave={(v) => onSave({ energy_end: v })} /></span>
        <label>Drive</label><select value={b.drive_profile} onChange={(e) => onSave({ drive_profile: e.target.value })}>{Object.entries(opts.drive_profiles).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
        <label>Emotion</label><select value={b.direction} onChange={(e) => onSave({ direction: e.target.value })}>{Object.entries(opts.directions).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
        <label>Vocals</label><select value={b.vocals} onChange={(e) => onSave({ vocals: e.target.value })}>{Object.entries(opts.vocals).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
        <label>Breakdowns</label><select value={b.breakdowns} onChange={(e) => onSave({ breakdowns: e.target.value })}>{opts.breakdowns.map((k) => <option key={k} value={k}>{k}</option>)}</select>
      </div>

      <div className="fsec">Atmosphere <span className="faint small">click: want → avoid → off</span></div>
      <div className="chips">
        {Object.entries(opts.axes).map(([a, l]) => {
          const st = b.atmosphere.includes(a) ? "high" : b.avoid.includes(a) ? "low" : "any";
          return <button key={a} className={"chip mood " + st} onClick={() => cycleAxis(a)}
            title={`${l}: ${st === "high" ? "wanted" : st === "low" ? "avoided" : "no preference"}. Click to change.`}>{st === "high" ? "▲ " : st === "low" ? "✕ " : ""}{l}</button>;
        })}
      </div>

      <div className="fsec">Styles <label className="small faint"><input type="checkbox" checked={b.styles_strict} onChange={(e) => onSave({ styles_strict: e.target.checked })} /> only these</label></div>
      <div className="chips">
        {styleOpts.slice(0, 24).map((s) => (
          <button key={s} className={"chip" + (b.styles.includes(s) ? " on" : "")} onClick={() => onSave({ styles: b.styles.includes(s) ? b.styles.filter((x) => x !== s) : [...b.styles, s] })}>{s}</button>
        ))}
      </div>

      <div className="fsec">Structure</div>
      <div className="bgrid">
        <label>Shape</label><select value={b.structure} onChange={(e) => onSave({ structure: e.target.value, stages: [] })}>{Object.entries(opts.structures).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
        {b.structure === "journey" && <><label>Peaks</label><select value={b.n_peaks} onChange={(e) => onSave({ n_peaks: Number(e.target.value), stages: [] })}>{[1, 2, 3].map((n) => <option key={n} value={n}>{n}</option>)}</select></>}
      </div>
      <div className="stages">
        {b.stages.map((s, i) => (
          <div key={i} className="stage-row">
            <StageName value={s.label} onSave={(label) => setStage(i, { label })} />
            <select value={s.kind} aria-label="Stage kind" onChange={(e) => setStage(i, { kind: e.target.value })} title={opts.stage_kinds[s.kind]?.goal}>
              {Object.entries(opts.stage_kinds).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
            </select>
            <Num label="Relative length" w={44} value={s.length} min={0.1} max={20} step={0.25} onSave={(v) => setStage(i, { length: v })} />
            <span className="stage-act">
              <button className="link small" onClick={() => moveStage(i, -1)} aria-label="Move stage earlier">↑</button>
              <button className="link small" onClick={() => moveStage(i, 1)} aria-label="Move stage later">↓</button>
              <button className="link small" onClick={() => b.stages.length > 1 && onSave({ stages: b.stages.filter((_, k) => k !== i) })} aria-label="Remove stage">✕</button>
            </span>
          </div>
        ))}
        <div className="stage-foot">
          <button className="link small" onClick={() => onSave({ stages: [...b.stages, { kind: "release", label: "Release", length: 1, level: 1 }] })}>+ stage</button>
          <button className="link small faint" onClick={() => onSave({ stages: [] })}>reset stages to the shape</button>
        </div>
      </div>

      <div className="fsec">Narrative <span className="faint small">your notes; not interpreted</span></div>
      <textarea className="ar-notes" value={notes} onChange={(e) => setNotes(e.target.value)} onBlur={() => notes !== b.narrative && onSave({ narrative: notes })}
        placeholder="e.g. open in fog, find the groove by the first hour, one euphoric moment, land soft" />
    </aside>
  );
}

function StageName({ value, onSave }: { value: string; onSave: (v: string) => void }) {
  const [v, setV] = useState(value);
  useEffect(() => setV(value), [value]);
  return <input value={v} aria-label="Stage name" onChange={(e) => setV(e.target.value)} onBlur={() => v.trim() && v !== value ? onSave(v.trim()) : setV(value)}
    onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()} />;
}

// ------------------------------------------------------------------ spine ---
function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [w, setW] = useState(900);
  useEffect(() => {
    if (!ref.current) return;
    // a hidden view (display: none) reports 0: keep the last real width instead of drawing negative bars
    const ro = new ResizeObserver(([e]) => { if (e.contentRect.width > 0) setW(e.contentRect.width); });
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  return [ref, w] as const;
}

function Spine({ set, slot, highlight, onSlot, onPlace, onCurve, onResetCurve }: {
  set: DJSet; slot: number | null; highlight: number[]; onSlot: (i: number) => void; onPlace: (id: number, at: number) => void;
  onCurve: (name: CurveName, pts: Pt[]) => void; onResetCurve: (name: CurveName) => void;
}) {
  const [wrap, W] = useWidth<HTMLDivElement>();
  const [edit, setEdit] = useState<CurveName | null>(null);
  const [draft, setDraft] = useState<Pt[] | null>(null);
  const [hover, setHover] = useState<number | null>(null);
  const drag = useRef<{ i: number } | null>(null);
  const svg = useRef<SVGSVGElement>(null);
  const n = set.slots.length;
  const L = 34, R = 12, T = 22, H = 250, GAP = 26, BH = 64;
  const x = (t: number) => L + t * (W - L - R);
  const y = (v: number) => T + ((10 - v) / 9) * H;
  const bpms = [...set.curves.bpm.map((p) => p[1]), ...set.slots.map((s) => s.track?.bpm).filter((b): b is number => !!b), ...set.brief.bpm_range];
  const bLo = Math.floor(Math.min(...bpms) - 1), bHi = Math.ceil(Math.max(...bpms) + 1);
  const by = (b: number) => T + H + GAP + ((bHi - b) / Math.max(bHi - bLo, 1)) * BH;
  const total = T + H + GAP + BH + 22;
  const toT = (cx: number) => Math.min(1, Math.max(0, (cx - L) / (W - L - R)));
  const fromY = (cy: number) => Math.min(10, Math.max(1, 10 - ((cy - T) / H) * 9));
  const fromBY = (cy: number) => Math.min(200, Math.max(60, bHi - ((cy - (T + H + GAP)) / BH) * (bHi - bLo)));
  const local = (e: React.MouseEvent | MouseEvent) => { const r = svg.current!.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
  const slotAt = (cx: number) => Math.min(n - 1, Math.max(0, Math.floor(toT(cx) * n)));
  const curve = (name: CurveName) => (edit === name && draft ? draft : set.curves[name]);
  const path = (pts: Pt[], yy: (v: number) => number) => pts.map((p, i) => `${i ? "L" : "M"}${x(p[0]).toFixed(1)},${yy(p[1]).toFixed(1)}`).join(" ");

  useEffect(() => {
    if (!edit) return;
    const mv = (e: MouseEvent) => {
      if (!drag.current || !draft) return;
      const [cx, cy] = local(e);
      const pts = draft.map((p) => [...p] as Pt);
      const i = drag.current.i;
      const lo = i > 0 ? pts[i - 1][0] : 0, hi = i < pts.length - 1 ? pts[i + 1][0] : 1;
      pts[i] = [i === 0 ? 0 : i === pts.length - 1 ? 1 : Math.min(hi, Math.max(lo, toT(cx))), edit === "bpm" ? fromBY(cy) : fromY(cy)];
      setDraft(pts);
    };
    const up = () => { if (drag.current && draft) onCurve(edit, draft.map(([t, v]) => [Math.round(t * 1000) / 1000, Math.round(v * 10) / 10])); drag.current = null; };
    window.addEventListener("mousemove", mv);
    window.addEventListener("mouseup", up);
    return () => { window.removeEventListener("mousemove", mv); window.removeEventListener("mouseup", up); };
  });
  useEffect(() => { setDraft(edit ? set.curves[edit].map((p) => [...p] as Pt) : null); }, [edit, set]);

  const filled = set.slots.filter((s) => s.track);
  const line = (key: "energy" | "drive" | "intensity") => {
    const segs: string[] = [];
    let cur = "";
    set.slots.forEach((s, i) => {
      const v = s.track?.[key];
      if (v == null) { if (cur) segs.push(cur); cur = ""; return; }
      cur += `${cur ? "L" : "M"}${x((i + 0.5) / n).toFixed(1)},${y(v).toFixed(1)}`;
    });
    if (cur) segs.push(cur);
    return segs.join(" ");
  };
  const ticks: number[] = [];
  const stepMin = set.brief.duration_min > 150 ? 30 : 15;
  for (let m = 0; m <= set.brief.duration_min; m += stepMin) ticks.push(m);

  return (
    <div className="spine" ref={wrap}>
      <div className="spine-bar">
        <span className="small dim">Spine</span>
        {(["energy", "drive", "intensity", "bpm"] as CurveName[]).map((c) => (
          <span key={c} className="legend-i small"><i style={{ background: CURVE_COLORS[c] }} />{CURVE_LABELS[c]}{set.custom.includes(c) && <span className="faint"> (yours)</span>}</span>
        ))}
        <span className="grow" />
        <span className="small faint">edit target:</span>
        {(["energy", "drive", "intensity", "bpm"] as CurveName[]).map((c) => (
          <button key={c} className={"link small" + (edit === c ? " on" : "")} onClick={() => setEdit(edit === c ? null : c)}>{c === "intensity" ? "emotion" : c}</button>
        ))}
        {edit && set.custom.includes(edit) && <button className="link small" onClick={() => { onResetCurve(edit); setEdit(null); }}>reset {edit} to the brief</button>}
      </div>
      <svg ref={svg} width={W} height={total} className={edit ? "editing" : ""}
        onDragOver={(e) => { if (e.dataTransfer.types.includes(DRAG_TRACK)) { e.preventDefault(); setHover(slotAt(local(e)[0])); } }}
        onDragLeave={() => setHover(null)}
        onDrop={(e) => { const id = Number(e.dataTransfer.getData(DRAG_TRACK)); if (id) onPlace(id, slotAt(local(e)[0])); setHover(null); }}
        onMouseMove={(e) => !edit && setHover(slotAt(local(e)[0]))} onMouseLeave={() => setHover(null)}
        onClick={(e) => { if (!edit) onSlot(slotAt(local(e)[0])); }}
        onDoubleClick={(e) => {
          if (!edit || !draft) return;
          const [cx, cy] = local(e); const t = toT(cx);
          const pts = [...draft, [t, edit === "bpm" ? fromBY(cy) : fromY(cy)] as Pt].sort((a, b) => a[0] - b[0]);
          onCurve(edit, pts);
        }}>
        {/* stage bands */}
        {set.spans.map((sp, i) => (
          <g key={i}>
            <rect x={x(sp.t0)} y={T} width={x(sp.t1) - x(sp.t0)} height={H} className={"band " + sp.kind + (i % 2 ? " alt" : "")} />
            <text x={x(sp.t0) + 4} y={T - 7} className="band-label"><title>{sp.goal}</title>{x(sp.t1) - x(sp.t0) - 8 >= sp.label.length * 6.6 ? sp.label : x(sp.t1) - x(sp.t0) > 22 ? sp.label.slice(0, Math.max(1, Math.floor((x(sp.t1) - x(sp.t0) - 14) / 6.6))) + "…" : ""}</text>
          </g>
        ))}
        {[2, 4, 6, 8, 10].map((v) => <g key={v}><line x1={L} x2={W - R} y1={y(v)} y2={y(v)} className="grid" /><text x={L - 6} y={y(v) + 3} className="axis" textAnchor="end">{v}</text></g>)}
        {/* slot columns */}
        {set.slots.map((_, i) => (
          <rect key={i} x={x(i / n)} y={T} width={x(1 / n) - x(0)} height={H} className={"col" + (i === slot ? " sel" : "") + (i === hover ? " hov" : "") + (highlight.includes(i) ? " hl" : "")} />
        ))}
        {/* target curves */}
        {(["intensity", "drive", "energy"] as const).map((c) => <path key={c} d={path(curve(c), y)} className="target" stroke={CURVE_COLORS[c]} />)}
        {/* actual */}
        {(["intensity", "drive", "energy"] as const).map((c) => <path key={c} d={line(c)} className={"actual " + c} stroke={CURVE_COLORS[c]} />)}
        {set.slots.map((s, i) => s.track?.energy != null && (
          <g key={i}>
            {s.track.intensity != null && <circle cx={x((i + 0.5) / n)} cy={y(s.track.intensity)} r={2.5} fill={CURVE_COLORS.intensity} />}
            {s.track.drive != null && <circle cx={x((i + 0.5) / n)} cy={y(s.track.drive)} r={2.5} fill={CURVE_COLORS.drive} />}
            <circle cx={x((i + 0.5) / n)} cy={y(s.track.energy)} r={3.5} fill={CURVE_COLORS.energy}><title>{`${s.track.title}\nenergy ${s.track.energy} · drive ${s.track.drive} · intensity ${s.track.intensity ?? "—"}`}</title></circle>
            {set.analysis.peaks.includes(i) && <text x={x((i + 0.5) / n)} y={y(s.track.energy) - 9} className="pk" textAnchor="middle">▲</text>}
            {set.analysis.valleys.includes(i) && <text x={x((i + 0.5) / n)} y={y(s.track.energy) + 15} className="vl" textAnchor="middle">▼</text>}
          </g>
        ))}
        {/* transitions between consecutive placed tracks */}
        {set.slots.map((s, i) => s.step && (
          <line key={i} x1={x(i / n)} x2={x(i / n)} y1={T + H - 8} y2={T + H} className={"tr " + (s.step.key && !KEY_OK.has(s.step.key) ? "bad" : (s.step.bpm_pct ?? 0) > 4 ? "bad" : "ok")}>
            <title>{`→ track ${i + 1}: key ${s.step.key ?? "?"}, tempo ${s.step.bpm_pct ?? "?"} %${s.step.half_double ? " (half/double)" : ""}, energy ${s.step.energy != null && s.step.energy > 0 ? "+" : ""}${s.step.energy ?? "?"}`}</title>
          </line>
        ))}
        {/* BPM lane */}
        <text x={L - 6} y={T + H + GAP - 6} className="axis" textAnchor="end">BPM</text>
        <rect x={L} y={T + H + GAP} width={W - L - R} height={BH} className="lane" />
        <text x={L - 6} y={by(bHi) + 8} className="axis" textAnchor="end">{bHi}</text>
        <text x={L - 6} y={by(bLo)} className="axis" textAnchor="end">{bLo}</text>
        <path d={path(curve("bpm"), by)} className="target" stroke={CURVE_COLORS.bpm} />
        {set.slots.map((s, i) => s.track?.bpm && <circle key={i} cx={x((i + 0.5) / n)} cy={by(s.track.bpm)} r={2.8} fill={CURVE_COLORS.bpm}><title>{`${s.track.bpm.toFixed(1)} BPM`}</title></circle>)}
        {/* time axis */}
        {ticks.map((m) => <text key={m} x={x(m / set.brief.duration_min)} y={total - 6} className="axis" textAnchor="middle">{fmtMin(m)}</text>)}
        {/* editable points */}
        {edit && draft?.map((p, i) => (
          <circle key={i} cx={x(p[0])} cy={edit === "bpm" ? by(p[1]) : y(p[1])} r={5} className="handle" stroke={CURVE_COLORS[edit]}
            onMouseDown={(e) => { e.stopPropagation(); if (e.altKey && draft.length > 2) { onCurve(edit, draft.filter((_, k) => k !== i)); return; } drag.current = { i }; }}>
            <title>{`${Math.round(p[0] * set.brief.duration_min)} min · ${p[1].toFixed(1)} — drag to move, ⌥-click to remove`}</title>
          </circle>
        ))}
      </svg>
      <div className="faint small spine-help">
        {edit ? `Editing the ${CURVE_LABELS[edit]} target: drag points, double-click to add one, ⌥-click to remove. Your curve replaces the generated one until you reset it.`
          : `Dashed: the target from your brief. Solid: the tracks you placed (${filled.length}/${n}). ▲ peak ▼ valley. Ticks under the graph: transitions (red = key clash or > 4 % tempo change). Positions assume ≈ ${set.slot_minutes} min per track. Click a column for suggestions; drop a track on it to place it.`}
      </div>
    </div>
  );
}

// -------------------------------------------------------------- slot strip ---
function SlotStrip({ set, slot, highlight, onSlot, onPlace, onMove, onClear, onRemoveSlot, onAddSlot, onOpenDna, onOpenTransition }: {
  set: DJSet; slot: number | null; highlight: number[]; onSlot: (i: number) => void; onPlace: (id: number, at: number) => void;
  onMove: (from: number, to: number) => void; onClear: (i: number) => void; onRemoveSlot: (i: number) => void; onAddSlot: () => void; onOpenDna: (id: number) => void;
  onOpenTransition?: (a: number, b: number) => void;
}) {
  const [over, setOver] = useState<number | null>(null);
  const strip = useRef<HTMLDivElement>(null);
  useEffect(() => { if (slot != null) strip.current?.querySelector(`[data-slot="${slot}"]`)?.scrollIntoView({ block: "nearest", inline: "nearest" }); }, [slot]);
  return (
    <div className="slotstrip" ref={strip}>
      {set.slots.map((s: Slot) => (
        <div key={s.idx} data-slot={s.idx}
          className={"slotcard" + (s.idx === slot ? " sel" : "") + (s.track ? "" : " empty") + (over === s.idx ? " over" : "") + (highlight.includes(s.idx) ? " hl" : "")}
          onClick={() => onSlot(s.idx)} onDoubleClick={() => s.track && onOpenDna(s.track.id)}
          draggable={!!s.track} onDragStart={(e) => { e.dataTransfer.setData(DRAG_SLOT, String(s.idx)); e.dataTransfer.effectAllowed = "move"; }}
          onDragOver={(e) => { if (e.dataTransfer.types.includes(DRAG_SLOT) || e.dataTransfer.types.includes(DRAG_TRACK)) { e.preventDefault(); setOver(s.idx); } }}
          onDragLeave={() => setOver(null)}
          onDrop={(e) => {
            setOver(null);
            const from = e.dataTransfer.getData(DRAG_SLOT);
            if (from !== "") onMove(Number(from), s.idx);
            else { const id = Number(e.dataTransfer.getData(DRAG_TRACK)); if (id) onPlace(id, s.idx); }
          }}>
          <div className="sc-head">
            <span className="mono">{s.idx + 1}</span>
            <span className="faint">{fmtMin(s.target.minute)}</span>
            <span className="sc-stage ell">{s.target.stage.label}</span>
          </div>
          {s.track ? (
            <>
              <div className="sc-track">
                <PlayCell t={s.track} />
                <span className="ell"><span className="strong ell">{s.track.title}</span><span className="dim ell">{s.track.artist}</span></span>
              </div>
              <div className="sc-vals mono">
                <span>{s.track.bpm?.toFixed(1)}</span><span>{s.track.key}</span>
                <span title="energy (target)">E{s.track.energy?.toFixed(1)}<span className="faint">/{s.target.energy?.toFixed(1)}</span></span>
                <span className="accent" title="drive">D{s.track.drive?.toFixed(1)}</span>
              </div>
              {s.step && (
                <button className={"sc-step small" + ((s.step.key && !KEY_OK.has(s.step.key)) || (s.step.bpm_pct ?? 0) > 4 ? " bad" : "")}
                  title="Open this transition in the Transition Lab"
                  onClick={(e) => { e.stopPropagation(); const prev = set.slots[s.idx - 1]?.track; if (prev && s.track && onOpenTransition) onOpenTransition(prev.id, s.track.id); }}>
                  ← {s.step.key ?? "?"} · {s.step.bpm_pct ?? "?"}%{s.step.energy != null ? ` · E${s.step.energy > 0 ? "+" : ""}${s.step.energy}` : ""}
                </button>
              )}
              <button className="sc-x" onClick={(e) => { e.stopPropagation(); onClear(s.idx); }} aria-label={`Remove ${s.track.title} from position ${s.idx + 1}`}>✕</button>
            </>
          ) : (
            <div className="sc-empty faint small">
              target E{s.target.energy?.toFixed(1)} D{s.target.drive?.toFixed(1)} · {s.target.bpm?.toFixed(0)} BPM
              <span>{s.idx === slot ? "suggestions →" : "click for suggestions"}</span>
              <button className="link small" onClick={(e) => { e.stopPropagation(); onRemoveSlot(s.idx); }}>remove position</button>
            </div>
          )}
          {s.missing && <div className="err small">track no longer in the library</div>}
        </div>
      ))}
      <button className="slotcard addslot" onClick={onAddSlot}>+ position</button>
    </div>
  );
}

// --------------------------------------------------------- recommendations ---
function RecPanel({ set, slot, rec, busy, onPlace, onOpenDna }: { set: DJSet; slot: number | null; rec: Recommendation | null; busy: boolean; onPlace: (id: number) => void; onOpenDna: (id: number) => void }) {
  if (slot == null) return <p className="faint small pad">Click a position in the spine or the strip to see candidates for it. Nothing is placed until you choose.</p>;
  const tg = set.slots[slot]?.target;
  return (
    <div className="recs">
      {tg && (
        <div className="rec-target">
          <div><span className="strong">Position {slot + 1}</span> <span className="faint">· {fmtMin(tg.minute)} · {tg.stage.label}</span></div>
          <div className="faint small">{tg.stage.goal}</div>
          <div className="mono small">target E {tg.energy?.toFixed(1)} · D {tg.drive?.toFixed(1)} · emotion {tg.intensity?.toFixed(1)} · {tg.bpm?.toFixed(1)} BPM</div>
          {rec?.neighbours && (
            <div className="small dim">
              {rec.neighbours.previous ? <>after <span className="strong">{rec.neighbours.previous.title}</span></> : "no track before it"}
              {rec.neighbours.next ? <> · before <span className="strong">{rec.neighbours.next.title}</span></> : ""}
            </div>
          )}
        </div>
      )}
      {busy && !rec && <p className="faint small pad">Scoring the library…</p>}
      {rec?.message && <p className="notice muted small">{rec.message}</p>}
      {rec && rec.candidates.length > 0 && (
        <>
          <div className="faint small">{rec.pool} tracks considered · drag one onto the spine or a position, or press place</div>
          {rec.candidates.map((c) => <CandidateRow key={c.track.id} c={c} onPlace={onPlace} onOpenDna={onOpenDna} criteria={rec.criteria ?? {}} />)}
          {rec.directions.length > 0 && <div className="fsec">Other directions</div>}
          {rec.directions.map((c) => <CandidateRow key={"d" + c.track.id} c={c} onPlace={onPlace} onOpenDna={onOpenDna} criteria={rec.criteria ?? {}} />)}
        </>
      )}
    </div>
  );
}

function CandidateRow({ c, onPlace, onOpenDna, criteria }: { c: Candidate; onPlace: (id: number) => void; onOpenDna: (id: number) => void; criteria: Record<string, string> }) {
  const [open, setOpen] = useState(false);
  const t: SetTrack = c.track;
  return (
    <div className="cand" draggable onDragStart={(e) => { e.dataTransfer.setData(DRAG_TRACK, String(t.id)); e.dataTransfer.effectAllowed = "copy"; }}>
      <div className="cand-head">
        <PlayCell t={t} />
        <span className="ell cand-title" onDoubleClick={() => onOpenDna(t.id)}>
          <span className="strong ell">{t.title}</span>
          <span className="dim ell">{t.artist}</span>
        </span>
        <span className="cand-score mono" title="overall fit, 0–100">{c.score}</span>
        <button className="btn small" onClick={() => onPlace(t.id)}>place</button>
      </div>
      {c.direction && <div className="cand-dir small">{c.direction}</div>}
      <div className="mono small dim">{t.bpm?.toFixed(1)} · {t.key} · E{t.energy?.toFixed(1)} D{t.drive?.toFixed(1)} · {t.style_primary ?? "—"} · {t.vocal_class ?? "—"}</div>
      <div className="cand-why small">{c.summary}</div>
      {c.problems.length > 1 && <div className="cand-bad small">{c.problems.slice(1, 3).join(" · ")}</div>}
      <button className="link small faint" onClick={() => setOpen(!open)}>{open ? "hide" : "show"} the ten criteria</button>
      {open && (
        <div className="crit">
          {Object.entries(criteria).map(([k, label]) => {
            const v = c.criteria[k];
            return (
              <div key={k} className="crit-row small">
                <span className="dim">{label}</span>
                {v == null ? <span className="faint">not judged{k === "groove" || k === "harmony" || k === "texture" ? " (no previous track)" : ""}</span>
                  : <span className="bar"><i style={{ width: `${Math.round(v * 100)}%` }} /></span>}
                <span className="mono faint">{v == null ? "" : Math.round(v * 100)}</span>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- analysis ---
function AnalysisPanel({ set, onHighlight, onSlot }: { set: DJSet; onHighlight: (s: number[]) => void; onSlot: (i: number) => void }) {
  const a = set.analysis;
  const icon = (f: Finding) => (f.severity === "warn" ? "!" : f.severity === "good" ? "✓" : "i");
  return (
    <div className="analysis" onMouseLeave={() => onHighlight([])}>
      <div className="faint small">Peaks, valleys and the story of the placed tracks, judged against your brief. Hover a note to see the positions it is about.</div>
      {a.findings.map((f, i) => (
        <div key={i} className={"finding " + f.severity} onMouseEnter={() => onHighlight(f.slots)} onClick={() => f.slots[0] != null && onSlot(f.slots[0])}>
          <span className="f-ic">{icon(f)}</span>
          <div><div className="strong">{f.title}</div><div className="small dim">{f.detail}</div></div>
        </div>
      ))}
      {a.stages.length > 0 && (
        <>
          <div className="fsec">Narrative stages</div>
          {a.stages.map((s, i) => (
            <div key={i} className={"stage-v small " + s.verdict} onMouseEnter={() => onHighlight(s.slots ?? [])}>
              <span className="strong">{s.label}</span>
              <span className="faint"> · {s.tracks} track{s.tracks === 1 ? "" : "s"} · {s.verdict}</span>
              <div className="dim">{s.detail}</div>
            </div>
          ))}
        </>
      )}
    </div>
  );
}
