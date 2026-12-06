import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  api, ENGINE, ExplorerTrack, MixDirection, MixNext, PreviewRender, PreviewSettings, SetSummary, SetTransitions, TPlan, TrackDNA,
  Transition, TTrack,
} from "../api";
import { PlayCell, player } from "../components/Player";
import { SECTION_COLORS } from "../components/Timeline";
import { fmtTime } from "../format";
import { C, WAVE } from "../theme";

/** Phase 6: how A mixes into B, why, and what it sounds like (a real render of both files). */

export interface LabRequest { a: number; b: number; setId?: number; key: number }

const DEFAULT_SETTINGS: PreviewSettings = {
  approach: "blend", gain_b_db: 0, swap: null, master: "a", stretch: "keylock", pre_bars: 8, post_bars: 8,
  match_loudness: true, phase_correct: true, nudge_ms: 0,
};
const APPROACH_LABEL: Record<string, string> = { blend: "Blend + bass swap", eq: "EQ blend", cut: "Cut" };
const OVERLAPS = [4, 8, 16, 32, 64];
const BAND_COLORS = { low: WAVE.low, mid: C.cheviot, high: C.lime };

function decode(b64: string): Uint8Array {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}
interface Wave { low: Uint8Array; mid: Uint8Array; high: Uint8Array; fps: number }
const waveOf = (d: TrackDNA | null): Wave | null =>
  d?.waveform ? { low: decode(d.waveform.low), mid: decode(d.waveform.mid), high: decode(d.waveform.high), fps: d.waveform.fps } : null;

/** Downbeat time of bar k from the analysed bar times (extrapolated on the grid beyond them). */
function barTime(d: TrackDNA, k: number): number {
  const bt = d.curves?.bar_t ?? [];
  const bar = 4 * (d.grid?.period ?? 0.5);
  if (!bt.length) return k * bar;
  if (k < 0) return bt[0] + k * bar;
  if (k < bt.length) return bt[Math.floor(k)] + (k - Math.floor(k)) * bar;
  return bt[bt.length - 1] + (k - (bt.length - 1)) * bar;
}
function barAt(d: TrackDNA, t: number): number {
  const bt = d.curves?.bar_t ?? [];
  let k = 0;
  while (k + 1 < bt.length && bt[k + 1] <= t) k++;
  return k;
}
const pct = (v: number) => `${Math.round(v * 100)}`;

export default function TransitionLab({ active, onOpenDna, request }: { active: boolean; onOpenDna: (id: number) => void; request: LabRequest | null }) {
  const [mode, setMode] = useState<"set" | "free" | "mix">("set");
  const [mixA, setMixA] = useState<TTrack | null>(null);
  const [mixTick, setMixTick] = useState(0);   // re-rank after you rate a transition
  const [sets, setSets] = useState<SetSummary[]>([]);
  const [setId, setSetId] = useState<number | null>(null);
  const [setData, setSetData] = useState<SetTransitions | null>(null);
  const [pair, setPair] = useState<{ a: number; b: number } | null>(null);
  const [tr, setTr] = useState<Transition | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [dna, setDna] = useState<{ a: TrackDNA | null; b: TrackDNA | null }>({ a: null, b: null });
  const [status, setStatus] = useState<{ available: boolean; reason: string | null; approaches: Record<string, string> } | null>(null);
  const [settings, setSettings] = useState<PreviewSettings>(DEFAULT_SETTINGS);
  const [renders, setRenders] = useState<PreviewRender[]>([]);
  const [cur, setCur] = useState(0);
  const [rendering, setRendering] = useState(false);
  const [freeA, setFreeA] = useState<TTrack | null>(null);

  useEffect(() => {
    api.previewStatus().then(setStatus).catch(() => {});
    api.sets().then((l) => { setSets(l); if (l.length && setId == null) setSetId(l[0].id); else if (!l.length) setMode("free"); });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => { if (active) api.sets().then(setSets).catch(() => {}); }, [active]);

  const loadSet = useCallback((id: number) => {
    api.setTransitions(id).then(setSetData).catch((e) => setErr(e.message));
  }, []);
  useEffect(() => { if (setId != null && mode === "set") loadSet(setId); }, [setId, mode, loadSet]);

  // a pair opened from elsewhere (Set Architect)
  useEffect(() => {
    if (!request) return;
    if (request.setId != null) { setMode("set"); setSetId(request.setId); } else setMode("free");
    setPair({ a: request.a, b: request.b });
  }, [request]);

  // load the pair
  useEffect(() => {
    if (!pair) { setTr(null); return; }
    let alive = true;
    setBusy(true); setErr(null); setRenders([]); setCur(0);
    api.transition(pair.a, pair.b).then((t) => {
      if (!alive) return;
      setTr(t);
      setSettings({ ...DEFAULT_SETTINGS, ...(t.user.settings ?? {}) });
    }).catch((e) => alive && setErr(e.message)).finally(() => alive && setBusy(false));
    Promise.all([api.trackDna(pair.a).catch(() => null), api.trackDna(pair.b).catch(() => null)]).then(([a, b]) => alive && setDna({ a, b }));
    return () => { alive = false; };
  }, [pair]);

  const save = async (body: Parameters<typeof api.saveTransition>[0]) => {
    try {
      const t = await api.saveTransition(body);
      setTr(t);
      if (mode === "set" && setId != null) loadSet(setId);
      if (mode === "mix" && (body.rating !== undefined || body.clear_rating || body.plan || body.reset_plan || body.accepted)) setMixTick((x) => x + 1);
      return t;
    } catch (e) { setErr((e as Error).message); return null; }
  };
  const setPlan = (p: Partial<TPlan>) => { if (tr) { setRenders([]); save({ a: tr.a.id, b: tr.b.id, plan: { ...tr.plan, ...p } }); } };

  const render = async (over?: Partial<PreviewSettings>) => {
    if (!tr) return;
    const s = { ...settings, ...over };
    setSettings(s);
    setRendering(true); setErr(null);
    try {
      const r = await api.renderPreview({ a: tr.a.id, b: tr.b.id, plan: tr.plan, ...s });
      setRenders((list) => {
        const i = list.findIndex((x) => x.url === r.url);
        const next = i >= 0 ? list.map((x, k) => (k === i ? r : x)) : [...list, r].slice(-6);
        setCur(i >= 0 ? i : next.length - 1);
        return next;
      });
    } catch (e) { setErr((e as Error).message); } finally { setRendering(false); }
  };

  return (
    <div className="page lab">
      <div className="ar-top">
        <div>
          <h1 className="page-title">Transition Lab</h1>
          <p className="page-sub">Pick a pair of tracks to see how they mix, why, and hear a real render of the blend. In Mix mode, start from one track and get the best tracks to mix into.</p>
        </div>
        {err && <div className="notice err small">{err}</div>}
      </div>
      <div className={"lab-body" + (mode === "mix" ? " mixing" : "")}>
        <aside className="lab-pairs">
          <div className="seg">
            <button className={mode === "set" ? "on" : ""} onClick={() => setMode("set")} disabled={!sets.length} title="The transitions in one of your sets">Set</button>
            <button className={mode === "free" ? "on" : ""} onClick={() => setMode("free")} title="Any two tracks">Two tracks</button>
            <button className={mode === "mix" ? "on" : ""} onClick={() => setMode("mix")} title="Start from one track: ARC suggests what to mix into it">Mix mode</button>
          </div>
          {mode === "mix" ? (
            <MixMode a={mixA} onA={(t) => { setMixA(t); setPair(null); }} pair={pair} onPick={(a, b) => setPair({ a, b })}
              status={status} active={active} tick={mixTick} />
          ) : mode === "set" ? (
            <SetPairs sets={sets} setId={setId} onSet={setSetId} data={setData} pair={pair} onPick={(a, b) => setPair({ a, b })} />
          ) : (
            <FreePick a={freeA ?? (tr?.a ?? null)} onA={(t) => { setFreeA(t); setPair(null); }}
              onB={(t) => { const a = freeA ?? tr?.a; if (a && a.id !== t.id) setPair({ a: a.id, b: t.id }); }} current={tr} />
          )}
        </aside>
        <div className="lab-main">
          {!pair && <div className="empty-hint dim">{mode === "set" ? "Pick a transition on the left. Each is scored out of 100; the weakest is marked, so start there."
            : mode === "mix" ? <MixHowTo hasA={!!mixA} /> : "Choose track A, then track B."}</div>}
          {pair && busy && !tr && <div className="dim small">Scoring the transition…</div>}
          {tr && (
            <>
              <PairHeader tr={tr} onOpenDna={onOpenDna} />
              <MixCues tr={tr} />
              <PlanPanel tr={tr} dna={dna} onPlan={setPlan} onReset={() => { setRenders([]); save({ a: tr.a.id, b: tr.b.id, reset_plan: true }); }} />
              <PreviewPanel tr={tr} dna={dna} status={status} settings={settings} onSettings={setSettings} renders={renders} cur={cur} onCur={setCur}
                rendering={rendering} onRender={render} active={active} />
            </>
          )}
        </div>
        <aside className="lab-side">
          {tr && <Breakdown tr={tr} onAccept={(ids) => save({ a: tr.a.id, b: tr.b.id, accepted: ids })}
            onRate={(r) => save({ a: tr.a.id, b: tr.b.id, ...(r == null ? { clear_rating: true } : { rating: r }) })}
            onNote={(n) => save({ a: tr.a.id, b: tr.b.id, note: n })} />}
        </aside>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ sources ---
function scoreClass(s: number | undefined) {
  return s == null ? "" : s >= 80 ? "s-strong" : s >= 65 ? "s-good" : s >= 50 ? "s-ok" : "s-weak";
}

function SetPairs({ sets, setId, onSet, data, pair, onPick }: {
  sets: SetSummary[]; setId: number | null; onSet: (id: number) => void; data: SetTransitions | null;
  pair: { a: number; b: number } | null; onPick: (a: number, b: number) => void;
}) {
  return (
    <div className="pairs">
      <select value={setId ?? ""} onChange={(e) => onSet(Number(e.target.value))} aria-label="Set">
        {sets.map((s) => <option key={s.id} value={s.id}>{s.name} · {s.filled}/{s.slots}</option>)}
      </select>
      {data && (
        <div className="faint small pairs-sum">
          {data.pairs.length} transitions{data.mean != null && <> · mean <span className="mono">{data.mean}</span></>}
        </div>
      )}
      {data && !data.pairs.length && <div className="dim small">Place at least two tracks in the set (Set Architect).</div>}
      {data?.pairs.map((p) => {
        const sel = pair?.a === p.a.id && pair?.b === p.b.id;
        const weak = data.weakest.some(([x, y]) => x === p.from_slot && y === p.to_slot);
        const open = (p.flags ?? []).filter((f) => !f.accepted).length;
        return (
          <button key={`${p.from_slot}-${p.to_slot}`} className={"pair" + (sel ? " sel" : "")} onClick={() => onPick(p.a.id, p.b.id)} disabled={!!p.error}>
            <span className="pair-pos mono faint">{p.from_slot + 1}→{p.to_slot + 1}{!p.adjacent && " ·gap"}</span>
            <span className={"pair-score mono " + scoreClass(p.score)}>{p.score ?? "–"}</span>
            <span className="pair-t">
              <span className="ellip">{p.a.title}</span>
              <span className="ellip dim">→ {p.b.title}</span>
              {p.error && <span className="faint small">{p.error}</span>}
            </span>
            <span className="pair-flags small">
              {open > 0 && <span className="badge warn" title={(p.flags ?? []).filter((f) => !f.accepted).map((f) => f.label).join(", ")}>{open}</span>}
              {weak && <span className="faint">weakest</span>}
              {p.custom_plan && <span className="faint" title="your own mix points">✎</span>}
            </span>
          </button>
        );
      })}
    </div>
  );
}

function FreePick({ a, onA, onB, current }: { a: TTrack | null; onA: (t: TTrack) => void; onB: (t: TTrack) => void; current: Transition | null }) {
  const [step, setStep] = useState<"a" | "b">(a ? "b" : "a");
  const [q, setQ] = useState("");
  const [res, setRes] = useState<ExplorerTrack[]>([]);
  useEffect(() => {
    const t = setTimeout(() => {
      const query = q.trim()
        ? { text: q.trim(), analysed_only: true, limit: 40 }
        : step === "b" && a ? { similar_to: a.id, analysed_only: true, limit: 40 } : { analysed_only: true, sort: "date_added", desc: true, limit: 40 };
      api.explore(query).then((r) => setRes(r.tracks)).catch(() => setRes([]));
    }, 180);
    return () => clearTimeout(t);
  }, [q, step, a]);
  const pick = (t: ExplorerTrack) => {
    const tt: TTrack = { id: t.id, title: t.title, artist: t.artist, bpm: t.bpm, key: t.key, energy: t.energy, drive: t.drive,
      vocal_class: t.vocal_class, artwork_id: t.artwork_id, duration: t.duration, style_primary: t.style_primary };
    if (step === "a") { onA(tt); setStep("b"); setQ(""); } else onB(tt);
  };
  return (
    <div className="pairs">
      <div className="free-slots">
        <button className={"free-slot" + (step === "a" ? " on" : "")} onClick={() => setStep("a")}>
          <span className="faint small">A · outgoing</span><span className="ellip">{a?.title ?? "choose…"}</span>
        </button>
        <button className={"free-slot" + (step === "b" ? " on" : "")} onClick={() => a && setStep("b")} disabled={!a}>
          <span className="faint small">B · incoming</span><span className="ellip">{current && current.a.id === a?.id ? current.b.title : "choose…"}</span>
        </button>
      </div>
      <input className="lab-search" placeholder={step === "a" ? "Search for track A" : "Search for track B (empty: sounds like A)"} value={q} onChange={(e) => setQ(e.target.value)} />
      <div className="free-res">
        {res.filter((t) => step === "a" || t.id !== a?.id).map((t) => (
          <button key={t.id} className="free-row" onClick={() => pick(t)}>
            <span className="ellip">{t.title}</span>
            <span className="ellip faint small">{t.artist}</span>
            <span className="mono faint small">{t.bpm?.toFixed(1) ?? "–"} · {t.key ?? "–"} · E {t.energy?.toFixed(1) ?? "–"}</span>
          </button>
        ))}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- mix mode ---
const DRAG_TYPE = "application/x-arc-track";
const DIRS: [MixDirection, string, string][] = [
  ["any", "Any", "any energy"], ["lift", "Lift ↑", "more energy than A"], ["hold", "Hold →", "about the same energy"], ["cool", "Cool ↓", "less energy than A"],
];
const toT = (t: ExplorerTrack | TTrack): TTrack => ({ id: t.id, title: t.title, artist: t.artist, bpm: t.bpm, key: t.key, energy: t.energy,
  drive: t.drive, vocal_class: t.vocal_class, artwork_id: t.artwork_id, duration: t.duration, style_primary: t.style_primary });
const sign = (x: number, d = 1) => (x > 0 ? "+" : x < 0 ? "−" : "±") + Math.abs(x).toFixed(d);

function MixHowTo({ hasA }: { hasA: boolean }) {
  return (
    <div className="mix-howto">
      <ol>
        <li className={hasA ? "done" : ""}><b>Drop a track</b> onto the deck on the left (or search and click it). It is the track playing now.</li>
        <li><b>See what mixes into it.</b> Every analysed track within the tempo range is scored with the transition rules; each suggestion
          comes with mix points on the 8-bar phrase grid, and warns about clashing keys, basslines and vocals.</li>
        <li><b>Audition.</b> ▶ renders the real blend of both files, so you can hear melodic clashes before you play it out. Click a suggestion
          to open it in full: adjust the mix points, try other blends.</li>
        <li><b>Decide by ear.</b> The score saves time; it does not choose for you. Rate what you hear: a transition you rate 1–2 stars stops
          being suggested. <b>Save mix cues</b> puts the mix points on hot cues for Rekordbox.</li>
      </ol>
    </div>
  );
}

function MixMode({ a, onA, pair, onPick, status, active, tick }: {
  a: TTrack | null; onA: (t: TTrack) => void; pair: { a: number; b: number } | null; onPick: (a: number, b: number) => void;
  status: { available: boolean; reason: string | null } | null; active: boolean; tick: number;
}) {
  const [q, setQ] = useState("");
  const [res, setRes] = useState<ExplorerTrack[]>([]);
  const [dir, setDir] = useState<MixDirection>("any");
  const [range, setRange] = useState(6);
  const [keys, setKeys] = useState(false);
  const [data, setData] = useState<MixNext | null>(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [over, setOver] = useState(false);
  const [aud, setAud] = useState<{ b: number; state: "rendering" | "playing" | "paused" } | null>(null);
  const audio = useRef<HTMLAudioElement | null>(null);

  useEffect(() => {
    const el = new Audio();
    el.addEventListener("ended", () => setAud((x) => (x ? { ...x, state: "paused" } : x)));
    audio.current = el;
    return () => { el.pause(); el.removeAttribute("src"); };
  }, []);
  useEffect(() => { if (!active) { audio.current?.pause(); setAud((x) => (x && x.state === "playing" ? { ...x, state: "paused" } : x)); } }, [active]);

  // search (empty: recently added) while no track is on the deck or the box has text
  useEffect(() => {
    const t = setTimeout(() => {
      const query = q.trim() ? { text: q.trim(), analysed_only: true, limit: 30 } : { analysed_only: true, sort: "date_added", desc: true, limit: 30 };
      api.explore(query).then((r) => setRes(r.tracks)).catch(() => setRes([]));
    }, 180);
    return () => clearTimeout(t);
  }, [q]);

  useEffect(() => {
    if (!a) { setData(null); return; }
    let alive = true;
    setLoading(true); setErr(null);
    api.nextTracks(a.id, { direction: dir, max_tempo_change: range, compatible_keys: keys, limit: 20 })
      .then((r) => alive && setData(r)).catch((e) => alive && setErr((e as Error).message)).finally(() => alive && setLoading(false));
    return () => { alive = false; };
  }, [a, dir, range, keys, tick]);

  const pick = (t: TTrack) => { onA(t); setQ(""); audio.current?.pause(); setAud(null); };
  const drop = (e: React.DragEvent) => {
    e.preventDefault(); setOver(false);
    const raw = e.dataTransfer.getData(DRAG_TYPE);
    if (raw) pick(JSON.parse(raw));
  };
  const drag = (t: TTrack) => (e: React.DragEvent) => { e.dataTransfer.setData(DRAG_TYPE, JSON.stringify(t)); e.dataTransfer.effectAllowed = "copy"; };

  const audition = async (sug: MixNext["suggestions"][number]) => {
    const el = audio.current;
    if (!el || !a) return;
    if (aud?.b === sug.b.id && aud.state !== "rendering") {
      if (aud.state === "playing") { el.pause(); setAud({ ...aud, state: "paused" }); } else { el.play(); setAud({ ...aud, state: "playing" }); }
      return;
    }
    el.pause();
    setAud({ b: sug.b.id, state: "rendering" }); setErr(null);
    try {
      const r = await api.renderPreview({ a: a.id, b: sug.b.id, plan: sug.plan, ...DEFAULT_SETTINGS, pre_bars: 4, post_bars: 8 });
      el.src = ENGINE + r.url;
      await el.play();
      setAud({ b: sug.b.id, state: "playing" });
    } catch (e) { setErr((e as Error).message); setAud(null); }
  };

  const sk = data?.skipped;
  return (
    <div className="pairs mix">
      <div className={"mix-deck" + (over ? " over" : "") + (a ? " full" : "")}
        onDragOver={(e) => { if (e.dataTransfer.types.includes(DRAG_TYPE)) { e.preventDefault(); setOver(true); } }}
        onDragLeave={() => setOver(false)} onDrop={drop}>
        <span className="faint small">Deck A · playing now</span>
        {a ? <>
          <span className="ellip strong">{a.title}</span>
          <span className="ellip dim small">{a.artist}</span>
          <span className="mono faint small">{a.bpm?.toFixed(1) ?? "–"} BPM · {a.key ?? "–"} · E {a.energy?.toFixed(1) ?? "–"}</span>
        </> : <span className="dim small">Drag a track here, or search below and click it.</span>}
      </div>

      <input className="lab-search" placeholder={a ? "Search to change deck A" : "Search for the track playing now"} value={q} onChange={(e) => setQ(e.target.value)} />
      {(q.trim() || !a) && (
        <div className="free-res mix-search">
          {res.map((t) => (
            <button key={t.id} className="free-row" draggable onDragStart={drag(toT(t))} onClick={() => pick(toT(t))} title="Click or drag onto deck A">
              <span className="ellip">{t.title}</span>
              <span className="ellip faint small">{t.artist}</span>
              <span className="mono faint small">{t.bpm?.toFixed(1) ?? "–"} · {t.key ?? "–"} · E {t.energy?.toFixed(1) ?? "–"}</span>
            </button>
          ))}
        </div>
      )}

      {a && !q.trim() && <>
        <div className="mix-filters">
          <span className="seg">
            {DIRS.map(([id, label, tip]) => <button key={id} className={dir === id ? "on" : ""} title={tip} onClick={() => setDir(id)}>{label}</button>)}
          </span>
          <span className="mix-filter-row">
            <select value={range} onChange={(e) => setRange(Number(e.target.value))} title="How far B's tempo may be from A's (half and double time count)">
              {[3, 6, 10].map((x) => <option key={x} value={x}>±{x}% BPM</option>)}
            </select>
            <label className="small" title="Leave out pairs whose keys clash (unless you accepted the clash)"><input type="checkbox" checked={keys} onChange={(e) => setKeys(e.target.checked)} /> compatible keys only</label>
          </span>
        </div>
        {loading && <div className="dim small">Scoring every track within ±{range}% BPM…</div>}
        {err && <div className="err small">{err}</div>}
        {data && !loading && (
          <div className="faint small pairs-sum">
            {data.considered} track{data.considered === 1 ? "" : "s"} scored{sk && (sk.tempo + sk.energy + sk.key + sk.rated_low + sk.same_song) > 0 && <> · left out: {[
              sk.tempo && `${sk.tempo} outside ±${range}% BPM`, sk.energy && `${sk.energy} wrong energy direction`, sk.key && `${sk.key} key clashes`,
              sk.rated_low && `${sk.rated_low} you rated 1–2★`, sk.same_song && `${sk.same_song} other cop${sk.same_song === 1 ? "y" : "ies"} of this song`].filter(Boolean).join(", ")}</>}
          </div>
        )}
        {data && !loading && !data.suggestions.length && <div className="dim small">Nothing fits. Widen the tempo range or change the energy direction.</div>}
        {!loading && data?.suggestions.map((s, i) => {
          const sel = pair?.a === a.id && pair?.b === s.b.id;
          const playing = aud?.b === s.b.id;
          return (
            <div key={s.b.id} className={"mix-sug" + (sel ? " sel" : "")} draggable onDragStart={drag(s.b)}>
              <button className="mix-sug-main" onClick={() => onPick(a.id, s.b.id)} title={s.summary}>
                <span className={"pair-score mono " + scoreClass(s.score)}>{s.score}</span>
                <span className="pair-t">
                  <span className="ellip">{i + 1}. {s.b.title}</span>
                  <span className="ellip dim">{s.b.artist}</span>
                  <span className="mono faint small">{s.b.bpm?.toFixed(1) ?? "–"} ({sign(s.tempo_change)}%{s.tempo_note ? `, ${s.tempo_note.replace("B in ", "")}` : ""}) · {s.b.key ?? "–"} · E {sign(s.energy_change)}</span>
                  <span className="mono faint small" title="Mix out of A at this bar; B comes in from this bar; overlap length">out {fmtTime(s.cues.a_out)} (bar {s.cues.a_out_bar}) → in {fmtTime(s.cues.b_in)} · {s.cues.bars} bars</span>
                  {(s.flags.length > 0 || s.rating) && (
                    <span className="mix-flags">
                      {s.flags.map((f) => <span key={f.id} className={"badge " + (f.id === "harmonic_clash" ? "err" : "warn")} title={f.detail}>{f.label.replace("Excessive ", "").replace("Conflicting ", "")}</span>)}
                      {s.rating ? <span className="faint small" title="your rating">{"★".repeat(s.rating)}</span> : null}
                    </span>
                  )}
                </span>
              </button>
              <span className="mix-sug-act">
                <button className={"btn small" + (playing && aud?.state === "playing" ? " on" : "")} disabled={status != null && !status.available}
                  title={status && !status.available ? status.reason ?? "" : "Hear the blend (renders both files)"} onClick={() => audition(s)}>
                  {playing ? (aud?.state === "rendering" ? "…" : aud?.state === "playing" ? "❚❚" : "▶") : "▶"}
                </button>
                <button className="btn small ghost" title="Make this deck A and see what mixes into it next" onClick={() => pick(s.b)}>A</button>
              </span>
            </div>
          );
        })}
        {data && !loading && data.suggestions.length > 0 && (
          <p className="faint small mix-foot">Ranked by the transition score; mix points sit on the 8-bar phrase grid. They are a starting point: listen, adjust, and trust your ear. Rating a transition 1–2★ (right panel) stops it being suggested.</p>
        )}
      </>}
    </div>
  );
}

function MixCues({ tr }: { tr: Transition }) {
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { setMsg(null); setErr(null); }, [tr.a.id, tr.b.id]);
  return (
    <div className="mix-cues small">
      <button className="btn small" title="A hot cue on A where you start mixing out, and one on B where it comes in, in their first empty pads"
        onClick={async () => {
          try {
            const r = await api.saveMixCues(tr.a.id, tr.b.id);
            setErr(null);
            setMsg(r.placed.map((p, i) => `${i === 0 ? "A" : "B"}: ${p.existing ? `already a cue on pad ${p.pad}` : `pad ${p.pad} “${p.name}” at ${fmtTime(p.start)}`}`).join(" · "));
          } catch (e) { setErr((e as Error).message); setMsg(null); }
        }}>Save mix cues</button>
      {msg && <span className="dim">{msg}. They go to Rekordbox with the XML export.</span>}
      {err && <span className="err">{err}</span>}
    </div>
  );
}

// --------------------------------------------------------------- the pair ---
function TrackChip({ t, side, onOpenDna }: { t: TTrack; side: string; onOpenDna: (id: number) => void }) {
  return (
    <div className="tchip">
      <PlayCell t={t} />
      <div className="tchip-t linkish" onClick={() => onOpenDna(t.id)} title="Open Track DNA">
        <span className="faint small">{side}</span>
        <span className="ellip strong">{t.title}</span>
        <span className="ellip dim small">{t.artist}</span>
        <span className="mono small dim">{t.bpm?.toFixed(1) ?? "–"} BPM · {t.key ?? "–"} · E {t.energy?.toFixed(1) ?? "–"} · D {t.drive?.toFixed(1) ?? "–"}</span>
      </div>
    </div>
  );
}

function PairHeader({ tr, onOpenDna }: { tr: Transition; onOpenDna: (id: number) => void }) {
  return (
    <div className="lab-head">
      <TrackChip t={tr.a} side="A · outgoing" onOpenDna={onOpenDna} />
      <div className="lab-arrow">→</div>
      <TrackChip t={tr.b} side="B · incoming" onOpenDna={onOpenDna} />
      <div className={"lab-score " + scoreClass(tr.score)} title="1–100, from the twelve criteria on the right">
        <span className="mono">{tr.score}</span><span className="faint small">/ 100</span>
      </div>
      <p className="lab-summary">{tr.summary}</p>
    </div>
  );
}

// ------------------------------------------------------------- mix points ---
function DeckOverview({ d, wave, from, len, label, onPick, kickFirst, kickLast }: {
  d: TrackDNA; wave: Wave | null; from: number; len: number; label: string; onPick: (bar: number) => void;
  kickFirst: number | null; kickLast: number | null;
}) {
  const ref = useRef<HTMLCanvasElement>(null);
  const wrap = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(800);
  const [hov, setHov] = useState<number | null>(null);
  const H = 54;
  const dur = d.analysis.duration;
  useEffect(() => {
    if (!wrap.current) return;
    const ro = new ResizeObserver(([e]) => setW(Math.max(300, Math.floor(e.contentRect.width))));
    ro.observe(wrap.current);
    return () => ro.disconnect();
  }, []);
  useEffect(() => {
    const c = ref.current;
    if (!c || !wave) return;
    const dpr = window.devicePixelRatio || 1;
    c.width = w * dpr; c.height = H * dpr;
    const g = c.getContext("2d")!;
    g.scale(dpr, dpr);
    g.clearRect(0, 0, w, H);
    const n = wave.low.length;
    for (let x = 0; x < w; x++) {
      const i0 = Math.floor((x / w) * n), i1 = Math.max(i0 + 1, Math.floor(((x + 1) / w) * n));
      let lo = 0, mi = 0, hi = 0;
      for (let i = i0; i < i1 && i < n; i++) { lo = Math.max(lo, wave.low[i]); mi = Math.max(mi, wave.mid[i]); hi = Math.max(hi, wave.high[i]); }
      const s = (v: number) => (v / 255) * (H / 2 - 2);
      g.fillStyle = "#2f6584"; g.fillRect(x, H / 2 - s(Math.max(lo, mi, hi)), 1, 2 * s(Math.max(lo, mi, hi)));
      g.fillStyle = "#7fa6c2"; g.fillRect(x, H / 2 - s(mi) * 0.8, 1, 2 * s(mi) * 0.8);
      g.fillStyle = C.sky; g.fillRect(x, H / 2 - s(lo) * 0.55, 1, 2 * s(lo) * 0.55);
    }
  }, [wave, w]);
  const X = (t: number) => (t / dur) * w;
  const t0 = barTime(d, from), t1 = barTime(d, from + len);
  const pick = (e: React.MouseEvent) => {
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
    const t = ((e.clientX - r.left) / r.width) * dur;
    let b = barAt(d, t);
    if (!e.altKey) b = Math.round(b / 4) * 4;
    onPick(b);
  };
  const hoverBar = (e: React.MouseEvent) => {
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
    let b = barAt(d, ((e.clientX - r.left) / r.width) * dur);
    if (!e.altKey) b = Math.round(b / 4) * 4;
    setHov(b);
  };
  return (
    <div className="deckov" ref={wrap}>
      <div className="deckov-label small"><span className="strong">{label}</span>
        <span className="mono faint"> bars {from + 1}–{from + len} · {fmtTime(t0)}–{fmtTime(t1)}</span>
        {hov != null && <span className="mono dim"> · click: bar {hov + 1}</span>}
      </div>
      <div className="deckov-area" onClick={pick} onMouseMove={hoverBar} onMouseLeave={() => setHov(null)}
        title="Click to move the mix point (snaps to 4-bar phrases; hold ⌥ for single bars)">
        <svg className="deckov-sec" width={w} height={8}>
          {d.segments.map((s) => <rect key={s.idx} x={X(s.start)} width={Math.max(1, X(s.end) - X(s.start))} y={0} height={8} fill={SECTION_COLORS[s.label] ?? "#333"}><title>{s.label} · {s.bars} bars</title></rect>)}
        </svg>
        <canvas ref={ref} style={{ width: w, height: H }} />
        <svg className="deckov-ov" width={w} height={H + 8}>
          {kickFirst != null && <line x1={X(barTime(d, kickFirst))} x2={X(barTime(d, kickFirst))} y1={8} y2={H + 8} className="kickmark"><title>kick starts</title></line>}
          {kickLast != null && <line x1={X(barTime(d, kickLast + 1))} x2={X(barTime(d, kickLast + 1))} y1={8} y2={H + 8} className="kickmark"><title>kick ends</title></line>}
          <rect x={X(t0)} y={0} width={Math.max(2, X(t1) - X(t0))} height={H + 8} className="win" />
          {hov != null && <line x1={X(barTime(d, hov))} x2={X(barTime(d, hov))} y1={0} y2={H + 8} className="hovmark" />}
        </svg>
      </div>
    </div>
  );
}

function PlanPanel({ tr, dna, onPlan, onReset }: { tr: Transition; dna: { a: TrackDNA | null; b: TrackDNA | null }; onPlan: (p: Partial<TPlan>) => void; onReset: () => void }) {
  const wa = useMemo(() => waveOf(dna.a), [dna.a]);
  const wb = useMemo(() => waveOf(dna.b), [dna.b]);
  const p = tr.plan;
  return (
    <section className="lab-sec">
      <div className="lab-sec-h">
        <span className="fsec-t">Mix points</span>
        <span className="small dim">overlap</span>
        <div className="seg small-seg">
          {OVERLAPS.map((L) => <button key={L} className={p.bars === L ? "on" : ""} onClick={() => onPlan({ bars: L })}>{L}</button>)}
        </div>
        <span className="small dim">bars</span>
        <span className="grow" />
        {tr.custom_plan
          ? <button className="link small" onClick={onReset}>back to the suggestion (A {tr.suggested.out_bar + 1} · B {tr.suggested.in_bar + 1} · {tr.suggested.bars})</button>
          : <span className="faint small">suggested: B's intro under A's last beat-driven bars, on the phrase</span>}
      </div>
      {dna.a && dna.b ? (
        <>
          <DeckOverview d={dna.a} wave={wa} from={p.out_bar} len={p.bars} label="A · mix out" onPick={(b) => onPlan({ out_bar: b })}
            kickFirst={tr.decks.a.kick_first} kickLast={tr.decks.a.kick_last} />
          <DeckOverview d={dna.b} wave={wb} from={p.in_bar} len={p.bars} label="B · mix in" onPick={(b) => onPlan({ in_bar: b })}
            kickFirst={tr.decks.b.kick_first} kickLast={tr.decks.b.kick_last} />
        </>
      ) : <div className="dim small">Loading waveforms…</div>}
      <div className="lab-ovl small dim">
        In the overlap: A plays <b>{tr.overlap.sections_a.join(" / ") || "–"}</b>, B plays <b>{tr.overlap.sections_b.join(" / ") || "–"}</b> ·
        bass A {pct(tr.overlap.bass_a)} % / B {pct(tr.overlap.bass_b)} % of their main sections ·
        density A {pct(tr.overlap.density_a)} % / B {pct(tr.overlap.density_b)} %
        {tr.overlap.voice_a != null && <> · vocals A {pct(tr.overlap.voice_a)} % / B {pct(tr.overlap.voice_b ?? 0)} %</>}
      </div>
    </section>
  );
}

// ---------------------------------------------------------------- preview ---
function PreviewPanel({ tr, dna, status, settings, onSettings, renders, cur, onCur, rendering, onRender, active }: {
  tr: Transition; dna: { a: TrackDNA | null; b: TrackDNA | null };
  status: { available: boolean; reason: string | null; approaches: Record<string, string> } | null;
  settings: PreviewSettings; onSettings: (s: PreviewSettings) => void; renders: PreviewRender[]; cur: number; onCur: (i: number) => void;
  rendering: boolean; onRender: (over?: Partial<PreviewSettings>) => void; active: boolean;
}) {
  const audio = useRef<HTMLAudioElement | null>(null);
  const [time, setTime] = useState(0);
  const [playing, setPlaying] = useState(false);
  const r = renders[cur] ?? null;
  const L = tr.plan.bars;
  const swap = settings.swap ?? L / 2;
  const S = (p: Partial<PreviewSettings>) => onSettings({ ...settings, ...p });

  useEffect(() => {
    const a = new Audio();
    a.preload = "auto";
    a.addEventListener("timeupdate", () => setTime(a.currentTime));
    a.addEventListener("play", () => setPlaying(true));
    a.addEventListener("pause", () => setPlaying(false));
    a.addEventListener("ended", () => setPlaying(false));
    audio.current = a;
    return () => { a.pause(); a.removeAttribute("src"); a.load(); };
  }, []);
  // switching between renders keeps the position, so versions can be compared at the same moment
  useEffect(() => {
    const a = audio.current;
    if (!a || !r) return;
    const url = ENGINE + r.url;
    if (a.src === url) return;
    const at = a.currentTime, was = !a.paused;
    a.src = url;
    a.addEventListener("loadedmetadata", () => { a.currentTime = Math.min(at, r.duration - 0.05); if (was) a.play().catch(() => {}); }, { once: true });
  }, [r]);
  useEffect(() => { if (!active) audio.current?.pause(); }, [active]);
  useEffect(() => { audio.current?.pause(); setTime(0); }, [tr.a.id, tr.b.id]);
  const toggle = useCallback(() => {
    const a = audio.current;
    if (!a || !r) return;
    if (a.paused) { player.stop(); a.play().catch(() => {}); } else a.pause();
  }, [r]);
  useEffect(() => {
    if (!active) return;
    const h = (e: KeyboardEvent) => {
      if (e.target instanceof Element && e.target.closest("input, textarea, select, button")) return;
      if (e.code === "Space" && r) { e.preventDefault(); toggle(); }
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [active, r, toggle]);

  if (status && !status.available) {
    return <section className="lab-sec"><div className="lab-sec-h"><span className="fsec-t">Preview</span></div>
      <div className="notice small">The audio preview is not available: {status.reason}. Scores and mix points still work.</div></section>;
  }
  return (
    <section className="lab-sec">
      <div className="lab-sec-h">
        <span className="fsec-t">Preview</span>
        <div className="seg small-seg">
          {Object.keys(APPROACH_LABEL).map((k) => (
            <button key={k} className={settings.approach === k ? "on" : ""} title={status?.approaches[k]} onClick={() => S({ approach: k })}>{APPROACH_LABEL[k]}</button>
          ))}
        </div>
        <span className="grow" />
        <button className="btn primary small" disabled={rendering} onClick={() => onRender()}>{rendering ? "Rendering…" : "Render"}</button>
      </div>
      <div className="lab-ctl small">
        <label title="The bar of the overlap where the bass changes hands (blend, EQ) or where the cut happens">
          {settings.approach === "cut" ? "cut at" : "bass swap at"} bar
          <input type="range" min={0} max={L} step={1} value={swap} onChange={(e) => S({ swap: Number(e.target.value) })} />
          <span className="mono">{swap}/{L}</span>
        </label>
        <label title="B's level relative to A after loudness matching">
          B level <input type="range" min={-12} max={12} step={0.5} value={settings.gain_b_db} onChange={(e) => S({ gain_b_db: Number(e.target.value) })} />
          <span className="mono">{settings.gain_b_db > 0 ? "+" : ""}{settings.gain_b_db.toFixed(1)} dB</span>
        </label>
        <span className="ctl-grp">tempo
          <span className="seg small-seg">
            <button className={settings.master === "a" ? "on" : ""} onClick={() => S({ master: "a" })} title="B is played at A's tempo">A's</button>
            <button className={settings.master === "b" ? "on" : ""} onClick={() => S({ master: "b" })} title="A is played at B's tempo">B's</button>
          </span>
          <span className="seg small-seg">
            <button className={settings.stretch === "keylock" ? "on" : ""} onClick={() => S({ stretch: "keylock" })} title="Time-stretch: pitch stays (small artefacts on big changes)">key lock</button>
            <button className={settings.stretch === "vinyl" ? "on" : ""} onClick={() => S({ stretch: "vinyl" })} title="Resample: no artefacts, pitch follows the tempo">vinyl</button>
          </span>
        </span>
        <label title="Measure where the kicks really are and line B's up with A's (beat grids can be tens of ms off)">
          <input type="checkbox" checked={settings.phase_correct} onChange={(e) => S({ phase_correct: e.target.checked })} /> align kicks
        </label>
        <span className="ctl-grp" title="Move B earlier (−) or later (+) by hand">nudge B
          <button className="link" onClick={() => S({ nudge_ms: settings.nudge_ms - 5 })}>−5</button>
          <input className="num" type="number" step={1} value={settings.nudge_ms} onChange={(e) => S({ nudge_ms: Number(e.target.value) || 0 })} />
          <button className="link" onClick={() => S({ nudge_ms: settings.nudge_ms + 5 })}>+5</button> ms
        </span>
        <label>pre <select value={settings.pre_bars} onChange={(e) => S({ pre_bars: Number(e.target.value) })}>{[0, 4, 8, 16].map((v) => <option key={v}>{v}</option>)}</select></label>
        <label>post <select value={settings.post_bars} onChange={(e) => S({ post_bars: Number(e.target.value) })}>{[0, 4, 8, 16].map((v) => <option key={v}>{v}</option>)}</select> bars</label>
      </div>
      {!r && !rendering && <div className="faint small">Render to hear both files mixed: beat-matched, with the EQ moves of the chosen approach. Nothing is written to your music files.</div>}
      {r && (
        <>
          <div className="lab-player">
            <button className="btn small" onClick={toggle} aria-label={playing ? "Pause preview" : "Play preview"}>{playing ? "❚❚" : "▶"}</button>
            <span className="mono small">{fmtTime(time)} / {fmtTime(r.duration)}</span>
            <div className="versions">
              {renders.map((x, i) => (
                <button key={x.url} className={"chip" + (i === cur ? " on" : "")} onClick={() => onCur(i)} title="Switch version at the same moment">
                  {APPROACH_LABEL[x.approach]} · {x.plan.bars} bars · swap {x.swap_bar}{x.gain_b_db ? ` · B ${x.gain_b_db > 0 ? "+" : ""}${x.gain_b_db} dB` : ""}{x.stretch === "vinyl" ? " · vinyl" : ""}{x.nudge_ms ? ` · ${x.nudge_ms > 0 ? "+" : ""}${x.nudge_ms} ms` : ""}
                </button>
              ))}
            </div>
          </div>
          <MixView r={r} dna={dna} time={time} onSeek={(t) => { if (audio.current) audio.current.currentTime = t; }} />
          <ul className="lab-notes small dim">
            <li>{r.approach_note}</li>
            <li>{r.master === "a" ? "B" : "A"} played {Math.abs(r.tempo_change_pct).toFixed(2)} % {r.tempo_change_pct >= 0 ? "faster" : "slower"}
              {r.stretch === "vinyl" ? `, pitch shifted ${r.pitch_semitones > 0 ? "+" : ""}${r.pitch_semitones} semitones (vinyl)` : " with key lock"}
              {r.half_double && " (half/double time)"}.</li>
            <li>B {r.loudness_match_db >= 0 ? "raised" : "lowered"} {Math.abs(r.loudness_match_db)} dB to match A's loudness{r.gain_b_db ? `, then ${r.gain_b_db > 0 ? "+" : ""}${r.gain_b_db} dB by you` : ""}.
              {r.peak_scale_db < 0 && ` Whole mix lowered ${Math.abs(r.peak_scale_db)} dB so it does not clip.`}</li>
            {r.phase_correct && r.phase.note && <li>Beat alignment: {r.phase.note}.</li>}
            {!r.phase_correct && <li>Beat alignment: on the analysed beat grids only.</li>}
            {r.nudge_ms !== 0 && <li>Nudged by you: {r.nudge_ms > 0 ? "+" : ""}{r.nudge_ms} ms.</li>}
          </ul>
        </>
      )}
    </section>
  );
}

function MixView({ r, dna, time, onSeek }: { r: PreviewRender; dna: { a: TrackDNA | null; b: TrackDNA | null }; time: number; onSeek: (t: number) => void }) {
  const wrap = useRef<HTMLDivElement>(null);
  const cv = useRef<HTMLCanvasElement>(null);
  const [w, setW] = useState(800);
  const wa = useMemo(() => waveOf(dna.a), [dna.a]);
  const wb = useMemo(() => waveOf(dna.b), [dna.b]);
  const LANE = 58, GAP = 16, TOP = 14;
  const H = TOP + 2 * LANE + GAP + 4;
  useEffect(() => {
    if (!wrap.current) return;
    const ro = new ResizeObserver(([e]) => setW(Math.max(300, Math.floor(e.contentRect.width))));
    ro.observe(wrap.current);
    return () => ro.disconnect();
  }, []);
  useEffect(() => {
    const c = cv.current;
    if (!c) return;
    const dpr = window.devicePixelRatio || 1;
    c.width = w * dpr; c.height = H * dpr;
    const g = c.getContext("2d")!;
    g.scale(dpr, dpr);
    g.clearRect(0, 0, w, H);
    const gain = (pts: [number, number][], t: number) => {
      if (t <= pts[0][0]) return pts[0][1];
      for (let i = 1; i < pts.length; i++) if (t <= pts[i][0]) {
        const [t0, g0] = pts[i - 1], [t1, g1] = pts[i];
        return t1 === t0 ? g1 : g0 + ((g1 - g0) * (t - t0)) / (t1 - t0);
      }
      return pts[pts.length - 1][1];
    };
    const lane = (wave: Wave | null, y0: number, srcAt: (t: number) => number | null, auto: PreviewRender["automation"]["a"]) => {
      if (!wave) return;
      const n = wave.low.length;
      for (let x = 0; x < w; x++) {
        const t = (x / w) * r.duration;
        const st = srcAt(t);
        if (st == null || st < 0) continue;
        const i = Math.floor(st * wave.fps);
        if (i >= n) continue;
        const half = LANE / 2 - 2, mid = y0 + LANE / 2;
        const bands: ["low" | "mid" | "high", number][] = [["high", wave.high[i]], ["mid", wave.mid[i]], ["low", wave.low[i]]];
        for (const [b, v] of bands) {
          const gv = gain(auto[b], t);
          const hgt = (v / 255) * half * (b === "low" ? 0.6 : b === "mid" ? 0.8 : 1);
          g.globalAlpha = 0.25 + 0.75 * gv;
          g.fillStyle = gv < 0.02 ? "#0f3d57" : BAND_COLORS[b];
          g.fillRect(x, mid - hgt, 1, Math.max(1, 2 * hgt));
        }
      }
      g.globalAlpha = 1;
    };
    const bAt = r.decks.b.at + r.b_shift_ms / 1000;
    lane(wa, TOP, (t) => r.decks.a.start + t * r.speed.a, r.automation.a);
    lane(wb, TOP + LANE + GAP, (t) => (t < bAt ? null : r.decks.b.start + (t - bAt) * r.speed.b), r.automation.b);
  }, [wa, wb, r, w, H]);
  const X = (t: number) => (t / r.duration) * w;
  const bars: number[] = [];
  for (let t = 0, k = 0; t <= r.duration + 1e-6; k++, t = k * r.bar_s) bars.push(t);
  const autoPath = (pts: [number, number][], y0: number) =>
    pts.concat([[r.duration, pts[pts.length - 1][1]]]).map(([t, gv], i) => `${i ? "L" : "M"}${X(t).toFixed(1)},${(y0 + LANE - 3 - gv * (LANE - 8)).toFixed(1)}`).join(" ");
  return (
    <div className="mixview" ref={wrap} onClick={(e) => { const rc = (e.currentTarget as HTMLElement).getBoundingClientRect(); onSeek(((e.clientX - rc.left) / rc.width) * r.duration); }}>
      <canvas ref={cv} style={{ width: w, height: H }} />
      <svg width={w} height={H} className="mix-ov">
        <rect x={X(r.overlap[0])} width={Math.max(0, X(r.overlap[1]) - X(r.overlap[0]))} y={0} height={H} className="ovl" />
        {bars.map((t, k) => <line key={k} x1={X(t)} x2={X(t)} y1={TOP - 4} y2={H} className={"barl" + ((k - r.pre_bars) % 4 === 0 ? " phrase" : "")} />)}
        {bars.filter((_, k) => (k - r.pre_bars) % 4 === 0).map((t) => {
          const k = Math.round(t / r.bar_s) - r.pre_bars;
          return <text key={t} x={X(t) + 2} y={10} className="axis">{k >= 0 && k <= r.bars ? `${k}` : ""}</text>;
        })}
        <line x1={X(r.swap)} x2={X(r.swap)} y1={0} y2={H} className="swapl" />
        <text x={X(r.swap) + 3} y={TOP + LANE + GAP - 4} className="axis swapt">{r.approach === "cut" ? "cut" : "bass swap"}</text>
        {(["low", "mid", "high"] as const).map((b) => (
          <g key={b}>
            <path d={autoPath(r.automation.a[b], TOP)} className="autol" stroke={BAND_COLORS[b]} />
            <path d={autoPath(r.automation.b[b], TOP + LANE + GAP)} className="autol" stroke={BAND_COLORS[b]} />
          </g>
        ))}
        <text x={4} y={TOP + 12} className="lane-l">A</text>
        <text x={4} y={TOP + LANE + GAP + 12} className="lane-l">B</text>
        <line x1={X(time)} x2={X(time)} y1={0} y2={H} className="playhead" />
      </svg>
      <div className="mix-legend small faint">
        bars of the overlap on top · fader lines: <span style={{ color: BAND_COLORS.low }}>low</span> <span style={{ color: BAND_COLORS.mid }}>mid</span> <span style={{ color: BAND_COLORS.high }}>high</span> · click to seek · Space plays
      </div>
    </div>
  );
}

// ------------------------------------------------------------- breakdown ---
function Breakdown({ tr, onAccept, onRate, onNote }: { tr: Transition; onAccept: (ids: string[]) => void; onRate: (r: number | null) => void; onNote: (n: string) => void }) {
  const [open, setOpen] = useState<string | null>(null);
  const [note, setNote] = useState(tr.user.note ?? "");
  useEffect(() => setNote(tr.user.note ?? ""), [tr.a.id, tr.b.id, tr.user.note]);
  const accepted = tr.flags.filter((f) => f.accepted).map((f) => f.id);
  const order = Object.keys(tr.labels).filter((k) => k in tr.criteria);
  return (
    <div className="lab-break">
      {tr.flags.length > 0 && (
        <div className="lab-flags">
          <div className="side-h">Flags</div>
          {tr.flags.map((f) => (
            <div key={f.id} className={"lab-flag" + (f.accepted ? " acc" : "")}>
              <div className="lab-flag-h">
                <span className="strong small">{f.label}</span>
                <label className="small faint" title="Harmonic and other rules are not mandatory: an intentional choice no longer counts against the score">
                  <input type="checkbox" checked={f.accepted}
                    onChange={(e) => onAccept(e.target.checked ? [...accepted, f.id] : accepted.filter((x) => x !== f.id))} /> intentional
                </label>
              </div>
              <div className="small dim">{f.detail}</div>
            </div>
          ))}
        </div>
      )}
      <div className="side-h">Why this score</div>
      <div className="crit">
        {order.map((k) => {
          const v = tr.criteria[k];
          const why = tr.reasons[k], bad = tr.problems[k];
          const ex = tr.excluded.includes(k);
          return (
            <div key={k} className={"lab-crit" + (ex ? " ex" : "")} onClick={() => setOpen(open === k ? null : k)}>
              <div className="crit-row small">
                <span className={ex ? "faint" : "dim"}>{tr.labels[k]}</span>
                <span className="bar"><i style={{ width: `${v * 100}%`, background: v >= 0.75 ? "var(--ok)" : v >= 0.45 ? "var(--warn)" : "var(--err)" }} /></span>
                <span className="mono faint">{Math.round(v * 100)}</span>
              </div>
              {(open === k || bad) && (why || bad) && (
                <div className="small lab-crit-t">
                  {why && <div className="cand-why">✓ {why}</div>}
                  {bad && <div className="cand-bad">! {bad}</div>}
                  {ex && <div className="faint">accepted as intentional: not counted</div>}
                </div>
              )}
            </div>
          );
        })}
      </div>
      {tr.similarity != null && <div className="faint small">Sound similarity {tr.similarity.toFixed(2)} (1 = identical).</div>}
      <div className="side-h">Your verdict</div>
      <div className="stars">
        {[1, 2, 3, 4, 5].map((n) => (
          <button key={n} className={"star" + ((tr.user.rating ?? 0) >= n ? " on" : "")} onClick={() => onRate(tr.user.rating === n ? null : n)} aria-label={`${n} of 5`}>★</button>
        ))}
      </div>
      <textarea className="ar-notes" placeholder="Notes on this transition (e.g. loop A's last 8 bars, filter B's hats)" value={note}
        onChange={(e) => setNote(e.target.value)} onBlur={() => note !== (tr.user.note ?? "") && onNote(note)} />
    </div>
  );
}
