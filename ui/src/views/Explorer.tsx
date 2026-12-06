import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, artworkUrl, Crate, TrashEntry, DupReview, DupReviewGroup, DupTrack, RemovePlan, RemoveResult, ExplorerQuery, ExplorerResult, ExplorerTrack, Facets, MapPoint, NearDupGroup, Overlooked, Range, Tag } from "../api";
import { fmtTime, keyName } from "../format";
import { TagChip, TagEditor } from "../components/UserControls";
import { NowPlaying, PlayButton, PlayCell, player } from "../components/Player";
import { AXES } from "./TrackDNA";
import { QualityBadge } from "../components/Quality";
import { C, CATEGORIES } from "../theme";

export type Tab = "find" | "map" | "overlooked" | "duplicates";
const VOCALS = ["instrumental", "vocal samples", "full vocals"];
const SORTS: [string, string][] = [
  ["similarity", "similarity"], ["energy", "energy"], ["drive", "drive"], ["bpm", "BPM"], ["date_added", "recently added"],
  ["artist", "artist"], ["title", "title"], ["rating", "rating"], ["duration", "duration"],
  ...AXES.map(([id, l]) => [`mood:${id}`, l.toLowerCase()] as [string, string]),
];
const EXAMPLE: ExplorerQuery = {
  bpm: [124, 130], moods: { darkness: [7, null], hypnotic: [7, null] }, drive: [7, null], vocal: ["instrumental"],
  energy: [5, null], sort: "drive", desc: true,
};

function num(v: string): number | null {
  const n = parseFloat(v);
  return Number.isFinite(n) ? n : null;
}

function RangeInput({ label, value, onChange, step = 1, placeholder }: { label: string; value?: Range; onChange: (r?: Range) => void; step?: number; placeholder?: [string, string] }) {
  const lo = value?.[0] ?? null, hi = value?.[1] ?? null;
  const set = (a: number | null, b: number | null) => onChange(a == null && b == null ? undefined : [a, b]);
  return (
    <div className="frange">
      <span className="flabel">{label}</span>
      <input type="number" step={step} placeholder={placeholder?.[0] ?? "min"} value={lo ?? ""} onChange={(e) => set(num(e.target.value), hi)} />
      <span className="faint">–</span>
      <input type="number" step={step} placeholder={placeholder?.[1] ?? "max"} value={hi ?? ""} onChange={(e) => set(lo, num(e.target.value))} />
    </div>
  );
}

function Chips({ items, selected, onToggle, render }: { items: { value: string; count: number }[]; selected: string[]; onToggle: (v: string) => void; render?: (v: string) => string }) {
  const [more, setMore] = useState(false);
  const shown = more ? items : items.slice(0, 10);
  return (
    <div className="chips">
      {shown.map((i) => (
        <button key={i.value} className={"chip" + (selected.includes(i.value) ? " on" : "")} onClick={() => onToggle(i.value)}>
          {render ? render(i.value) : i.value} <span className="faint">{i.count}</span>
        </button>
      ))}
      {items.length > 10 && <button className="chip more" onClick={() => setMore(!more)}>{more ? "less" : `+${items.length - 10}`}</button>}
    </div>
  );
}

/** mood chip cycles: any -> high (>=7) -> low (<=4) -> any */
function MoodChips({ moods, onChange }: { moods: Record<string, Range>; onChange: (m: Record<string, Range>) => void }) {
  return (
    <div className="chips">
      {AXES.map(([id, label]) => {
        const r = moods[id];
        const state = !r ? "any" : r[0] != null && r[0] >= 6 ? "high" : r[1] != null && r[1] <= 5 ? "low" : "custom";
        const next = () => {
          const m = { ...moods };
          if (state === "any") m[id] = [7, null];
          else if (state === "high") m[id] = [null, 4];
          else delete m[id];
          onChange(m);
        };
        return (
          <button key={id} className={"chip mood " + state} onClick={next}
            title={`${label}: ${state === "any" ? "any" : state === "high" ? "high (7+)" : state === "low" ? "low (4 or less)" : "custom range"}. Click for high, then low, then any.`}>
            {state === "high" ? "▲ " : state === "low" ? "▼ " : ""}{label}{state === "custom" ? ` ${r![0] ?? ""}–${r![1] ?? ""}` : ""}
          </button>
        );
      })}
    </div>
  );
}

function describe(q: ExplorerQuery, tags: Tag[]): string[] {
  const out: string[] = [];
  const r = (x?: Range, u = "") => (x ? `${x[0] ?? "…"}–${x[1] ?? "…"}${u}` : "");
  if (q.text) out.push(`“${q.text}”`);
  if (q.bpm) out.push(r(q.bpm, " BPM") + (q.bpm_halfdouble ? " (½/2×)" : ""));
  if (q.key_compatible) out.push(`mixes with ${q.key_compatible}`);
  if (q.energy) out.push("energy " + r(q.energy));
  if (q.drive) out.push("drive " + r(q.drive));
  for (const [ax, rg] of Object.entries(q.moods ?? {})) {
    const l = AXES.find(([i]) => i === ax)?.[1].toLowerCase();
    out.push(rg[0] != null && rg[0] >= 6 ? l! : rg[1] != null && rg[1] <= 5 ? `not ${l}` : `${l} ${r(rg)}`);
  }
  if (q.vocal?.length) out.push(q.vocal.join(" / "));
  if (q.styles?.length) out.push(q.styles.join(" / "));
  if (q.genres?.length) out.push("genre tag: " + q.genres.join(" / "));
  if (q.groove?.length) out.push(q.groove.join(" + "));
  if (q.texture?.length) out.push(q.texture.join(" + "));
  if (q.tags_all?.length) out.push("tagged " + q.tags_all.map((t) => tags.find((x) => x.id === t)?.name).join(" + "));
  if (q.tags_none?.length) out.push("not " + q.tags_none.map((t) => tags.find((x) => x.id === t)?.name).join(", "));
  if (q.duration) out.push(`${q.duration[0] != null ? Math.round(q.duration[0] / 60) : "…"}–${q.duration[1] != null ? Math.round(q.duration[1] / 60) : "…"} min`);
  if (q.rating_min) out.push(`≥${q.rating_min}★`);
  return out;
}

const toggle = (arr: string[] | undefined, v: string) => {
  const a = arr ?? [];
  const n = a.includes(v) ? a.filter((x) => x !== v) : [...a, v];
  return n.length ? n : undefined;
};

export default function Explorer({ active = true, rev, onOpenDna, seed, onSeedUsed, openTab, onTabUsed, onChanged }: { active?: boolean; rev: number; onOpenDna: (id: number) => void; seed?: number | null; onSeedUsed?: () => void; openTab?: Tab | null; onTabUsed?: () => void; onChanged?: () => void }) {
  const [tab, setTab] = useState<Tab>("find");
  useEffect(() => { if (openTab) { setTab(openTab); onTabUsed?.(); } }, [openTab, onTabUsed]);
  const [facets, setFacets] = useState<Facets | null>(null);
  const [tags, setTags] = useState<Tag[]>([]);
  const [crates, setCrates] = useState<Crate[]>([]);
  const [q, setQ] = useState<ExplorerQuery>({ sort: "artist" });
  const [res, setRes] = useState<ExplorerResult | null>(null);
  const [seedTrack, setSeedTrack] = useState<ExplorerTrack | null>(null);
  const [sel, setSel] = useState<number[]>([]);
  const selTrack = useMemo(() => (sel.length ? res?.tracks.find((t) => t.id === sel[sel.length - 1]) ?? null : null), [sel, res]);
  const [err, setErr] = useState<string | null>(null);
  const [userRev, setUserRev] = useState(0);
  const [activeCrate, setActiveCrate] = useState<number | null>(null);

  const reloadUser = useCallback(() => {
    api.tags().then(setTags);
    api.crates().then(setCrates);
    setUserRev((r) => r + 1);
  }, []);

  useEffect(() => {
    api.facets().then(setFacets);
    reloadUser();
  }, [rev, reloadUser]);

  // seed from elsewhere (Track DNA → Find similar)
  useEffect(() => {
    if (seed != null) {
      setTab("find");
      setQ({ similar_to: seed, sort: "similarity", limit: 200 });
      onSeedUsed?.();
    }
  }, [seed, onSeedUsed]);

  useEffect(() => {
    let alive = true;
    const t = setTimeout(() => {
      api.explore({ limit: 1500, ...q }).then((r) => { if (alive) { setRes(r); setErr(null); } }).catch((e) => setErr(e.message));
    }, 150);
    return () => { alive = false; clearTimeout(t); };
  }, [q, rev, userRev]);

  useEffect(() => {
    if (q.similar_to == null) { setSeedTrack(null); return; }
    api.explore({ text: "", limit: 100000 }).then((r) => setSeedTrack(r.tracks.find((t) => t.id === q.similar_to) ?? null));
  }, [q.similar_to]);

  const upd = (p: Partial<ExplorerQuery>) => { setActiveCrate(null); setQ((o) => ({ ...o, ...p })); };
  const summary = describe(q, tags);
  const filtersOn = summary.length > 0;

  const findSimilar = (id: number) => { setActiveCrate(null); setQ((o) => ({ ...o, similar_to: id, sort: "similarity" })); setTab("find"); };

  const saveSmart = async () => {
    const name = prompt("Name for this smart crate:", summary.join(", ").slice(0, 60));
    if (!name) return;
    const { similar_to, ...rest } = q;
    if (similar_to != null && !confirm("Smart crates save filters; the ‘similar to’ seed is saved too. Continue?")) return;
    await api.createCrate(name, "smart", similar_to != null ? q : rest);
    reloadUser();
  };
  const newManual = async () => {
    const name = prompt("Name for the new crate:");
    if (!name) return;
    const c = await api.createCrate(name, "manual");
    if (sel.length) await api.crateTracks(c.id, sel);
    reloadUser();
  };
  const openCrate = (c: Crate) => {
    setActiveCrate(c.id);
    setTab("find");
    setQ(c.kind === "smart" ? { ...(c.query ?? {}) } : { crate: c.id, sort: "artist" });
  };

  return (
    <div className="page explorer">
      <div className="ex-top">
        <div>
          <h1 className="page-title tight">Explorer</h1>
          <p className="page-sub">Find tracks by feel, see your library as a map, and clean up duplicates.</p>
        </div>
        <div className="tabs">
          {(["find", "map", "overlooked", "duplicates"] as Tab[]).map((t) => (
            <button key={t} className={tab === t ? "on" : ""} onClick={() => setTab(t)}>{{ find: "Find", map: "Map", overlooked: "Overlooked", duplicates: "Duplicates" }[t]}</button>
          ))}
        </div>
        {facets && facets.with_models < facets.library && (
          <div className="notice muted small">Mood, vocals, style and sound similarity need the model stage: {facets.with_models} of {facets.library} tracks done. Run it from the Overview page.</div>
        )}
      </div>

      <div className="ex-body">
        <aside className="ex-side">
          <div className="side-h">Crates <button className="link" onClick={newManual}>+ new{sel.length ? ` with ${sel.length}` : ""}</button></div>
          {crates.length === 0 && <p className="faint small">None yet. Save filters as a smart crate, or make a manual one.</p>}
          {crates.map((c) => (
            <div key={c.id} className={"side-row" + (activeCrate === c.id ? " on" : "")} onClick={() => openCrate(c)}>
              <span>{c.kind === "smart" ? "⚡ " : "▤ "}{c.name}</span>
              <span className="faint small">{c.kind === "manual" ? c.count : ""}</span>
              <button className="x" title="Delete crate (tracks are not touched)" onClick={async (e) => { e.stopPropagation(); if (confirm(`Delete crate “${c.name}”? Tracks are not affected.`)) { await api.deleteCrate(c.id); reloadUser(); } }}>×</button>
            </div>
          ))}
          <div className="side-h">Tags</div>
          {tags.length === 0 && <p className="faint small">Add tags from the results or from Track DNA.</p>}
          {tags.map((t) => {
            const inc = q.tags_all?.includes(t.id), exc = q.tags_none?.includes(t.id);
            return (
              <div key={t.id} className={"side-row" + (inc ? " on" : exc ? " off" : "")} title="click: require → exclude → ignore"
                onClick={() => {
                  if (!inc && !exc) upd({ tags_all: [...(q.tags_all ?? []), t.id] });
                  else if (inc) upd({ tags_all: q.tags_all!.filter((x) => x !== t.id).length ? q.tags_all!.filter((x) => x !== t.id) : undefined, tags_none: [...(q.tags_none ?? []), t.id] });
                  else upd({ tags_none: q.tags_none!.filter((x) => x !== t.id).length ? q.tags_none!.filter((x) => x !== t.id) : undefined });
                }}>
                <span><i className="dot" style={{ background: t.color }} />{exc ? "not " : ""}{t.name}</span>
                <span className="faint small">{t.count}</span>
                <button className="x" title="Delete tag" onClick={async (e) => { e.stopPropagation(); if (confirm(`Delete tag “${t.name}” from ${t.count} tracks?`)) { await api.deleteTag(t.id); reloadUser(); } }}>×</button>
              </div>
            );
          })}
        </aside>

        {tab === "find" && (
          <>
            <aside className="ex-filters">
              <input className="fsearch" placeholder="Artist, title, label…" value={q.text ?? ""} onChange={(e) => upd({ text: e.target.value || undefined })} />
              <div className="fbtns">
                <button className="link" onClick={() => { setActiveCrate(null); setQ({ ...EXAMPLE }); }} title="124–130 BPM · dark · hypnotic · high drive · instrumental · medium-to-high energy">example search</button>
                {filtersOn && <button className="link" onClick={() => { setActiveCrate(null); setQ({ sort: "artist" }); }}>clear</button>}
                {filtersOn && <button className="link" onClick={saveSmart}>save as smart crate</button>}
              </div>
              <RangeInput label="BPM" value={q.bpm} step={0.5} onChange={(bpm) => upd({ bpm })} placeholder={facets?.bpm_range ? [String(Math.floor(facets.bpm_range[0])), String(Math.ceil(facets.bpm_range[1]))] : undefined} />
              <label className="fcheck"><input type="checkbox" checked={!!q.bpm_halfdouble} onChange={(e) => upd({ bpm_halfdouble: e.target.checked || undefined })} /> include half/double time</label>
              <div className="frange">
                <span className="flabel">Key</span>
                <input placeholder="mixes with… (8A, Am)" value={q.key_compatible ?? ""} onChange={(e) => upd({ key_compatible: e.target.value.trim().toUpperCase() || undefined })} style={{ width: 150 }} />
              </div>
              <RangeInput label="Energy" value={q.energy} step={0.5} onChange={(energy) => upd({ energy })} placeholder={["1", "10"]} />
              <RangeInput label="Drive" value={q.drive} step={0.5} onChange={(drive) => upd({ drive })} placeholder={["1", "10"]} />
              <RangeInput label="Length (min)" value={q.duration ? [q.duration[0] != null ? q.duration[0] / 60 : null, q.duration[1] != null ? q.duration[1] / 60 : null] : undefined}
                onChange={(r) => upd({ duration: r ? [r[0] != null ? r[0] * 60 : null, r[1] != null ? r[1] * 60 : null] : undefined })} />
              <div className="fsec">Mood <span className="faint small">click: high / low</span></div>
              <MoodChips moods={q.moods ?? {}} onChange={(m) => upd({ moods: Object.keys(m).length ? m : undefined })} />
              <div className="fsec">Vocals</div>
              <Chips items={(facets?.vocal ?? []).filter((v) => VOCALS.includes(v.value) || true)} selected={q.vocal ?? []} onToggle={(v) => upd({ vocal: toggle(q.vocal, v) })} />
              <div className="fsec">Style <span className="faint small">model, Discogs styles</span></div>
              <Chips items={facets?.styles ?? []} selected={q.styles ?? []} onToggle={(v) => upd({ styles: toggle(q.styles, v) })} />
              <div className="fsec">Groove</div>
              <Chips items={facets?.groove ?? []} selected={q.groove ?? []} onToggle={(v) => upd({ groove: toggle(q.groove, v) })} />
              <div className="fsec">Texture</div>
              <Chips items={facets?.texture ?? []} selected={q.texture ?? []} onToggle={(v) => upd({ texture: toggle(q.texture, v) })} />
              <div className="fsec">Genre tag <span className="faint small">from your files</span></div>
              <Chips items={facets?.genres ?? []} selected={q.genres ?? []} onToggle={(v) => upd({ genres: toggle(q.genres, v) })} />
              <div className="fsec">Rating</div>
              <div className="chips">
                {[0, 3, 4, 5].map((n) => (
                  <button key={n} className={"chip" + ((q.rating_min ?? 0) === n ? " on" : "")} onClick={() => upd({ rating_min: n || undefined })}>{n ? `≥ ${n}★` : "any"}</button>
                ))}
              </div>
            </aside>

            <section className="ex-results">
              {seedTrack && (
                <div className="seedbar">
                  <span className="faint">similar to</span>
                  {seedTrack.artwork_id && <img src={artworkUrl(seedTrack.artwork_id)!} alt="" />}
                  <span className="strong">{seedTrack.artist} – {seedTrack.title}</span>
                  <button className="link" onClick={() => upd({ similar_to: undefined, sort: q.sort === "similarity" ? "artist" : q.sort })}>remove</button>
                  <Weights value={q.weights} aspects={facets?.aspects ?? []} missing={res?.similarity?.missing_aspects ?? []} onChange={(weights) => upd({ weights })} />
                </div>
              )}
              <div className="ex-bar">
                <span className="ex-count"><span className="strong">{res?.total ?? "…"}</span> <span className="dim">of {facets?.library ?? "…"} tracks</span></span>
                <span className="ex-summary">{summary.map((s) => <span key={s} className="qchip">{s}</span>)}</span>
                <label className="dim small">sort <select value={q.sort ?? "artist"} onChange={(e) => upd({ sort: e.target.value, desc: undefined })}>
                  {SORTS.filter(([k]) => k !== "similarity" || q.similar_to != null).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
                </select></label>
                <button className="link small" onClick={() => upd({ desc: !(q.desc ?? ["similarity", "date_added", "energy", "drive", "rating"].includes(q.sort ?? "")) })}>⇅</button>
              </div>
              {sel.length > 0 && (
                <div className="selbar">
                  <span className="strong">{sel.length} selected</span>
                  {sel.length === 1 && selTrack && <PlayButton t={selTrack} />}
                  {sel.length === 1 && <button className="btn small" onClick={() => findSimilar(sel[0])}>Find similar</button>}
                  <TagEditor trackIds={sel} current={[]} onChanged={reloadUser} />
                  <select value="" onChange={async (e) => { const id = Number(e.target.value); if (id) { await api.crateTracks(id, sel); reloadUser(); } }}>
                    <option value="">add to crate…</option>
                    {crates.filter((c) => c.kind === "manual").map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                  </select>
                  {activeCrate != null && crates.find((c) => c.id === activeCrate)?.kind === "manual" && (
                    <button className="link" onClick={async () => { await api.crateTracks(activeCrate, sel, true); setSel([]); reloadUser(); }}>remove from crate</button>
                  )}
                  <button className="link" onClick={() => setSel([])}>clear</button>
                </div>
              )}
              {err && <div className="notice">{err}</div>}
              <Results rows={res?.tracks ?? []} tags={tags} sel={sel} setSel={setSel} onOpenDna={onOpenDna} onSimilar={findSimilar} showSim={q.similar_to != null} />
            </section>
          </>
        )}
        {tab === "map" && <LibraryMap query={q} matches={res?.tracks} onOpenDna={onOpenDna} onSimilar={findSimilar} />}
        {tab === "overlooked" && <OverlookedView rev={userRev} onOpenDna={onOpenDna} onSimilar={findSimilar} />}
        {tab === "duplicates" && <DuplicatesView onOpenDna={onOpenDna} onChanged={onChanged} />}
      </div>
      <NowPlaying active={active} onOpenDna={onOpenDna} fallback={selTrack} />
    </div>
  );
}

function Weights({ value, aspects, missing, onChange }: { value?: Record<string, number>; aspects: { id: string; label: string; default: number }[]; missing: string[]; onChange: (w: Record<string, number>) => void }) {
  const w = (id: string) => value?.[id] ?? aspects.find((a) => a.id === id)?.default ?? 0;
  return (
    <div className="weights">
      {aspects.map((a) => (
        <label key={a.id} title={a.label + (missing.includes(a.id) ? " — not available for this track" : "")} className={missing.includes(a.id) ? "na" : ""}>
          <span>{a.id}</span>
          <input type="range" min={0} max={1} step={0.05} value={w(a.id)} onChange={(e) => onChange({ ...Object.fromEntries(aspects.map((x) => [x.id, w(x.id)])), [a.id]: parseFloat(e.target.value) })} />
        </label>
      ))}
    </div>
  );
}

function topMoods(m: Record<string, number>) {
  return Object.entries(m).filter(([, v]) => v >= 7.5).sort((a, b) => b[1] - a[1]).slice(0, 3).map(([k]) => AXES.find(([i]) => i === k)?.[1].toLowerCase());
}

function Results({ rows, tags, sel, setSel, onOpenDna, onSimilar, showSim }: { rows: ExplorerTrack[]; tags: Tag[]; sel: number[]; setSel: (s: number[]) => void; onOpenDna: (id: number) => void; onSimilar: (id: number) => void; showSim: boolean }) {
  const last = useRef<number | null>(null);
  const tagMap = useMemo(() => new Map(tags.map((t) => [t.id, t])), [tags]);
  const click = (e: React.MouseEvent, i: number) => {
    const id = rows[i].id;
    if (e.shiftKey && last.current != null) {
      const [a, b] = [Math.min(last.current, i), Math.max(last.current, i)];
      setSel(Array.from(new Set([...sel, ...rows.slice(a, b + 1).map((r) => r.id)])));
    } else if (e.metaKey || e.ctrlKey) setSel(sel.includes(id) ? sel.filter((x) => x !== id) : [...sel, id]);
    else setSel(sel.length === 1 && sel[0] === id ? [] : [id]);
    last.current = i;
  };
  if (!rows.length) return <p className="faint pad">No tracks match these filters.</p>;
  return (
    <div className="ex-table">
      <div className={"ex-row head" + (showSim ? " sim" : "")}>
        <span /><span>title · artist</span><span>style</span><span>BPM</span><span>key</span><span>E</span><span>D</span><span>vocals</span><span>character</span>{showSim && <span>match</span>}<span />
      </div>
      {rows.map((r, i) => (
        <div key={r.id} className={"ex-row" + (sel.includes(r.id) ? " sel" : "") + (showSim ? " sim" : "")} onClick={(e) => click(e, i)} onDoubleClick={() => onOpenDna(r.id)}>
          <PlayCell t={r} />
          <span className="ex-title">
            <span className="strong ell">{r.title}</span>
            <span className="dim ell">{r.artist}{r.tags.length > 0 && <> {r.tags.map((t) => tagMap.get(t)).filter(Boolean).map((t) => <TagChip key={t!.id} tag={t!} />)}</>}{r.rating ? <span className="faint"> {"★".repeat(r.rating)}</span> : null}</span>
            {showSim && r.why && <span className="why faint small ell">{r.why.slice(0, 3).join(" · ")}</span>}
          </span>
          <span className="small dim ell">{r.style_primary ?? "—"}</span>
          <span className="mono">{r.bpm?.toFixed(1) ?? "—"}</span>
          <span className="mono" title={keyName(r.key) ?? ""}>{r.key ?? "—"}</span>
          <span className="mono">{r.energy?.toFixed(1) ?? "—"}</span>
          <span className="mono accent">{r.drive?.toFixed(1) ?? "—"}</span>
          <span className="small dim">{r.vocal_class ?? "—"}</span>
          <span className="small ell">{topMoods(r.moods).join(", ") || <span className="faint">—</span>}</span>
          {showSim && <span className="mono" title={Object.entries(r.aspects ?? {}).map(([k, v]) => `${k} ${v == null ? "—" : Math.round(v * 100)}`).join(" · ")}>{r.similarity != null ? Math.round(r.similarity * 100) : "—"}</span>}
          <span className="rowact"><button className="link small" onClick={(e) => { e.stopPropagation(); onSimilar(r.id); }} title="Find similar">≈</button><span className="faint small">{fmtTime(r.duration ?? 0)}</span></span>
        </div>
      ))}
    </div>
  );
}

const COLOR_BY: [string, string][] = [["energy", "energy"], ["drive", "drive"], ["style", "style"], ["vocal", "vocals"], ...AXES.map(([id, l]) => [`mood:${id}`, l.toLowerCase()] as [string, string])];
const PALETTE = CATEGORIES;

function ramp(v: number) {
  const t = Math.max(0, Math.min(1, (v - 1) / 9));
  const a = [34, 84, 118], b = [221, 255, 85];   // low: deep blue, high: Isotonic Water lime
  return `rgb(${a.map((x, i) => Math.round(x + (b[i] - x) * t)).join(",")})`;
}

function LibraryMap({ query, matches, onOpenDna, onSimilar }: { query: ExplorerQuery; matches?: ExplorerTrack[]; onOpenDna: (id: number) => void; onSimilar: (id: number) => void }) {
  const [pts, setPts] = useState<MapPoint[] | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [basis, setBasis] = useState("");
  const [missing, setMissing] = useState(0);
  const [colorBy, setColorBy] = useState("energy");
  const [hover, setHover] = useState<MapPoint | null>(null);
  const [view, setView] = useState({ k: 1, x: 0, y: 0 });
  const [busy, setBusy] = useState(false);
  const wrap = useRef<HTMLDivElement>(null);
  const cv = useRef<HTMLCanvasElement>(null);
  const [size, setSize] = useState({ w: 800, h: 600 });
  const drag = useRef<{ x: number; y: number; vx: number; vy: number; moved: boolean } | null>(null);
  const filtered = Object.keys(query).some((k) => !["sort", "desc", "limit", "weights"].includes(k));
  const matchSet = useMemo(() => (filtered && matches ? new Set(matches.map((m) => m.id)) : null), [filtered, matches]);

  const load = (recompute = false) => {
    setBusy(true);
    api.libraryMap(recompute).then((r) => { setPts(r.points); setMsg(r.message ?? null); setBasis(r.basis ?? ""); setMissing(r.missing ?? 0); }).catch((e) => setMsg(e.message)).finally(() => setBusy(false));
  };
  useEffect(() => load(), []);
  useEffect(() => {
    if (!wrap.current) return;
    const ro = new ResizeObserver(([e]) => e.contentRect.width > 0 && setSize({ w: Math.floor(e.contentRect.width), h: Math.max(420, Math.floor(e.contentRect.height)) }));
    ro.observe(wrap.current);
    return () => ro.disconnect();
  }, []);

  const styles = useMemo(() => {
    const c = new Map<string, number>();
    pts?.forEach((p) => p.style && c.set(p.style, (c.get(p.style) ?? 0) + 1));
    return [...c.entries()].sort((a, b) => b[1] - a[1]).slice(0, 9).map(([s]) => s);
  }, [pts]);
  const color = useCallback((p: MapPoint) => {
    if (colorBy === "style") { const i = styles.indexOf(p.style ?? ""); return i >= 0 ? PALETTE[i] : "#3d6078"; }
    if (colorBy === "vocal") return p.vocal === "full vocals" ? C.lime : p.vocal === "vocal samples" ? C.sky : "#3d6078";
    const v = colorBy.startsWith("mood:") ? p.moods[colorBy.slice(5)] : (p as unknown as Record<string, number | null>)[colorBy];
    return v == null ? "#1a4c68" : ramp(v);
  }, [colorBy, styles]);

  const P = useCallback((p: MapPoint) => {
    const pad = 24;
    return [pad + (p.x * (size.w - 2 * pad) - size.w / 2) * view.k + size.w / 2 + view.x, pad + (p.y * (size.h - 2 * pad) - size.h / 2) * view.k + size.h / 2 + view.y];
  }, [size, view]);

  useEffect(() => {
    const c = cv.current;
    if (!c || !pts) return;
    const dpr = window.devicePixelRatio || 1;
    c.width = size.w * dpr; c.height = size.h * dpr;
    const g = c.getContext("2d")!;
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, size.w, size.h);
    const r = Math.max(2.2, Math.min(6, 2.6 * Math.sqrt(view.k)));
    for (const pass of [0, 1]) {
      for (const p of pts) {
        const m = !matchSet || matchSet.has(p.id);
        if ((pass === 0) === m) continue;
        const [x, y] = P(p);
        g.globalAlpha = m ? 0.9 : 0.12;
        g.fillStyle = color(p);
        g.beginPath(); g.arc(x, y, r, 0, Math.PI * 2); g.fill();
      }
    }
    g.globalAlpha = 1;
    if (hover) { const [x, y] = P(hover); g.strokeStyle = "#fff"; g.lineWidth = 1.5; g.beginPath(); g.arc(x, y, r + 3, 0, Math.PI * 2); g.stroke(); }
  }, [pts, size, view, color, matchSet, hover, P]);

  const nearest = (mx: number, my: number) => {
    let best: MapPoint | null = null, bd = 100;
    for (const p of pts ?? []) { const [x, y] = P(p); const d = (x - mx) ** 2 + (y - my) ** 2; if (d < bd) { bd = d; best = p; } }
    return best;
  };

  return (
    <section className="ex-map">
      <div className="ex-bar">
        <span className="dim small">colour by</span>
        <select value={colorBy} onChange={(e) => setColorBy(e.target.value)}>{COLOR_BY.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
        {matchSet && <span className="qchip">{matchSet.size} match the Find filters</span>}
        <span className="grow" />
        <button className="link small" onClick={() => setView({ k: 1, x: 0, y: 0 })}>reset view</button>
        {missing > 0 && !busy && <span className="faint small">{missing} newly analysed track{missing > 1 ? "s" : ""} not on the map yet</span>}
        <button className="link small" disabled={busy} onClick={() => load(true)}>{busy ? "computing…" : "recompute"}</button>
      </div>
      {colorBy === "style" && <div className="maplegend small">{styles.map((s, i) => <span key={s}><i style={{ background: PALETTE[i] }} />{s}</span>)}<span><i style={{ background: "#55524c" }} />other</span></div>}
      <div className="map-wrap" ref={wrap}>
        {msg && <p className="faint pad">{msg}</p>}
        {!pts && !msg && <p className="faint pad">Projecting the library…</p>}
        <canvas ref={cv} style={{ width: size.w, height: size.h }}
          onWheel={(e) => { const f = Math.exp(-e.deltaY * 0.0015); const rect = e.currentTarget.getBoundingClientRect(); const mx = e.clientX - rect.left - size.w / 2, my = e.clientY - rect.top - size.h / 2;
            setView((v) => { const k = Math.max(0.6, Math.min(30, v.k * f)); const s = k / v.k; return { k, x: mx - (mx - v.x) * s, y: my - (my - v.y) * s }; }); }}
          onMouseDown={(e) => { drag.current = { x: e.clientX, y: e.clientY, vx: view.x, vy: view.y, moved: false }; }}
          onMouseMove={(e) => {
            const d = drag.current;
            if (d) { const dx = e.clientX - d.x, dy = e.clientY - d.y; if (Math.abs(dx) + Math.abs(dy) > 3) d.moved = true; if (d.moved) { setView((v) => ({ ...v, x: d.vx + dx, y: d.vy + dy })); return; } }
            setHover(nearest(e.nativeEvent.offsetX, e.nativeEvent.offsetY));
          }}
          onMouseUp={(e) => { const d = drag.current; drag.current = null; if (d && !d.moved) { const p = nearest(e.nativeEvent.offsetX, e.nativeEvent.offsetY); if (p) { if (e.shiftKey) player.toggle(p); else (e.altKey ? onSimilar : onOpenDna)(p.id); } } }}
          onMouseLeave={() => { drag.current = null; setHover(null); }} />
        {hover && (() => { const [x, y] = P(hover); return (
          <div className="map-tip" style={{ left: Math.min(x + 12, size.w - 240), top: Math.min(y + 12, size.h - 90) }}>
            <div className="strong">{hover.title}</div><div className="dim">{hover.artist}</div>
            <div className="mono small">{hover.bpm?.toFixed(1)} · {hover.key} · E{hover.energy?.toFixed(1)} D{hover.drive?.toFixed(1)}</div>
            <div className="small dim">{hover.style}{hover.vocal ? ` · ${hover.vocal}` : ""}</div>
          </div>); })()}
      </div>
      <p className="faint small">{basis} Scroll to zoom, drag to pan, click a track to open its DNA, ⇧-click to listen, ⌥-click to find similar.</p>
    </section>
  );
}

function BriefRow({ t, onOpenDna, onSimilar }: { t: { id: number; title: string | null; artist: string | null; bpm: number | null; key: string | null; energy: number | null; drive: number | null; artwork_id: number | null; style_primary: string | null; because?: string; path?: string }; onOpenDna: (id: number) => void; onSimilar?: (id: number) => void }) {
  return (
    <div className="brief-row" onDoubleClick={() => onOpenDna(t.id)}>
      <PlayCell t={t} />
      <span className="ex-title"><span className="strong ell">{t.title}</span><span className="dim ell">{t.artist}{t.path ? <span className="faint"> · {t.path}</span> : null}</span></span>
      <span className="small dim ell">{t.style_primary ?? ""}</span>
      <span className="mono small">{t.bpm?.toFixed(1) ?? "—"} · {t.key ?? "—"} · E{t.energy?.toFixed(1) ?? "—"} D{t.drive?.toFixed(1) ?? "—"}</span>
      <span className="small faint ell">{t.because}</span>
      <span className="rowact">
        <button className="link small" onClick={() => onOpenDna(t.id)}>DNA</button>
        {onSimilar && <button className="link small" onClick={() => onSimilar(t.id)}>≈</button>}
      </span>
    </div>
  );
}

function OverlookedView({ rev, onOpenDna, onSimilar }: { rev: number; onOpenDna: (id: number) => void; onSimilar: (id: number) => void }) {
  const [o, setO] = useState<Overlooked | null>(null);
  useEffect(() => { api.overlooked().then(setO); }, [rev]);
  if (!o) return <p className="faint pad">Looking…</p>;
  return (
    <section className="ex-results overlooked">
      <p className="lede small">Tracks you have not touched in this app: never opened in Track DNA, rated, tagged or put in a crate. You have touched {o.touched} so far, and {o.loved} count as favourites. {o.note}</p>
      {o.groups.map((g) => (
        <div key={g.id} className="ogroup">
          <h3>{g.title} <span className="faint small">{g.tracks.length}</span></h3>
          <p className="faint small">{g.basis}</p>
          {g.tracks.slice(0, 25).map((t) => <BriefRow key={t.id} t={t} onOpenDna={onOpenDna} onSimilar={onSimilar} />)}
        </div>
      ))}
    </section>
  );
}

function fmtSize(b: number | null | undefined) {
  if (!b) return "—";
  return b >= 1e9 ? `${(b / 1e9).toFixed(2)} GB` : `${Math.round(b / 1e6)} MB`;
}

function DupRow({ t, removing, isSuggested, onToggle, onOpenDna }: { t: DupTrack; removing: boolean; isSuggested: boolean; onToggle: (rm: boolean) => void; onOpenDna: (id: number) => void }) {
  return (
    <div className={"dupt" + (removing ? " rm" : "")} onDoubleClick={() => onOpenDna(t.id)}>
      <span className="choice">
        <button className={"keep" + (!removing ? " on" : "")} onClick={() => onToggle(false)}>keep</button>
        <button className={"rm" + (removing ? " on" : "")} onClick={() => onToggle(true)}>trash</button>
      </span>
      <QualityBadge v={t.quality} conf={t.quality_confidence} />
      <span className="ell small" title={t.path}>
        <span className="mono">{t.rel_path}</span>
        {isSuggested && <span className="ok-t small"> · suggested keep</span>}
      </span>
      <span className="mono small dim">{(t.format ?? "").toUpperCase()} · {t.sample_rate ? `${t.sample_rate / 1000}k` : "—"}{t.bit_depth ? `/${t.bit_depth}` : t.bitrate ? ` ${Math.round(t.bitrate / 1000)}k` : ""}</span>
      <span className="mono small faint">{fmtSize(t.file_size)}</span>
      <span className="chips">
        {t.in_rekordbox ? <span className="chip rb" title={`In your Rekordbox collection, played ${t.rb_play_count ?? 0}×`}>RB {t.rb_play_count ?? 0}×</span> : null}
        {t.in_sets ? <span className="chip" title="Used in sets">set {t.in_sets}</span> : null}
        {t.in_crates ? <span className="chip" title="In crates">crate {t.in_crates}</span> : null}
        {t.hot_cues ? <span className="chip" title="Hot cues">cues {t.hot_cues}</span> : null}
        {t.rating ? <span className="chip">{"★".repeat(t.rating)}</span> : null}
      </span>
    </div>
  );
}

function DuplicatesView({ onOpenDna, onChanged }: { onOpenDna: (id: number) => void; onChanged?: () => void }) {
  const [rv, setRv] = useState<DupReview | null>(null);
  const [near, setNear] = useState<{ count: number; groups: NearDupGroup[] } | null>(null);
  const [rm, setRm] = useState<Set<number>>(new Set());
  const [plan, setPlan] = useState<RemovePlan | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [done, setDone] = useState<RemoveResult | null>(null);
  const [rev, setRev] = useState(0);
  const [show, setShow] = useState<"all" | "certain" | "check">("all");
  const [log, setLog] = useState<TrashEntry[]>([]);

  useEffect(() => {
    setRv(null);
    api.dupReview().then((r) => {
      setRv(r);
      setRm(new Set());   // nothing is selected until you choose
    });
    api.nearDuplicates().then(setNear);
    api.trashLog().then(setLog).catch(() => undefined);
  }, [rev]);
  const restore = async (ids: number[]) => {
    try {
      const r = await api.restoreTrash(ids);
      if (r.failed.length) setErr(r.failed.map((f) => f.error).join("; "));
      setRev((x) => x + 1);
      onChanged?.();
    } catch (e) { setErr((e as Error).message); }
  };

  if (!rv) return <p className="faint pad">Comparing…</p>;
  const sizeOf = new Map(rv.groups.flatMap((g) => g.tracks.map((t) => [t.id, t.file_size ?? 0] as [number, number])));
  const bytes = [...rm].reduce((a, id) => a + (sizeOf.get(id) ?? 0), 0);
  const toggle = (g: DupReviewGroup, id: number, remove: boolean) => {
    const n = new Set(rm);
    if (remove) n.add(id); else n.delete(id);
    if (g.tracks.every((t) => n.has(t.id))) { setErr("Keep at least one copy in each group."); return; }
    setErr(null);
    setRm(n);
  };
  const review = async () => {
    setErr(null);
    try { setPlan(await api.dupPlan([...rm])); } catch (e) { setErr((e as Error).message); }
  };
  const go = async () => {
    if (!plan) return;
    setBusy(true);
    try {
      const r = await api.dupTrash(plan.items.map((i) => i.id));
      setDone(r);
      setPlan(null);
      setRev((x) => x + 1);
      onChanged?.();
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  const groups = rv.groups.filter((g) => show === "all" || (show === "certain") === g.certain);
  const versions = near?.groups.filter((g) => g.kind === "versions" && g.verdict !== "same recording") ?? [];

  return (
    <section className="ex-results">
      <div className="dupbar">
        <span><span className="strong">{rv.count}</span> duplicate groups · <span className="mono">{fmtSize(rv.reclaimable)}</span> in extra copies</span>
        <span className="seg">
          {(["all", "certain", "check"] as const).map((k) => (
            <button key={k} className={show === k ? "on" : ""} onClick={() => setShow(k)}>{{ all: "all", certain: "identical", check: "to check" }[k]}</button>
          ))}
        </span>
        <span className="grow" />
        <span className="small">{rm.size} file{rm.size === 1 ? "" : "s"} selected · <span className="mono">{fmtSize(bytes)}</span></span>
        <button className="btn small" title="In every identical group, select all copies except the suggested one"
          onClick={() => setRm(new Set(rv.groups.filter((g) => g.certain).flatMap((g) => g.tracks.filter((t) => t.id !== g.keep).map((t) => t.id))))}>
          Select suggested (identical only)</button>
        <button className="btn small ghost" onClick={() => setRm(new Set())} disabled={!rm.size}>Clear</button>
        <button className="btn primary small" disabled={!rm.size || busy} onClick={review}>Review & move to Trash…</button>
      </div>
      {err && <p className="err small">{err}</p>}
      {done && (
        <div className="notice">
          Moved {done.moved} file{done.moved === 1 ? "" : "s"} ({fmtSize(done.bytes)}) to the Trash. <b>Restore</b> below puts them back while they are still in the Trash.
          {done.backup && <> Database backed up first ({done.backup}).</>}
          {done.failed.length > 0 && <div className="err small">{done.failed.length} not moved: {done.failed.slice(0, 3).map((f) => `${f.path.split("/").pop()}: ${f.error}`).join("; ")}</div>}
        </div>
      )}
      <p className="lede small">
        Choose <b>trash</b> on the copies you don't want. Files are only moved to the macOS Trash, never deleted, can be restored here, and one
        copy of each group is always kept. The suggested keep is real lossless first, then higher resolution, then the copy in Rekordbox and your sets.
        A copy inside a folder you use as a playlist disappears from that folder. Groups marked <i>to check</i> are not byte-identical: listen first.
      </p>
      {groups.map((g) => (
        <div key={g.key} className="dupg">
          <div className="dupg-head">
            <span className={"dup-kind " + (g.certain ? "exact-audio" : "probable")}>{g.kind}</span>
            <span className="strong">{g.tracks[0].artist} – {g.tracks[0].title}</span>
            <span className="faint small">{g.basis}{g.similarity != null ? ` · similarity ${g.similarity.toFixed(3)}` : ""}</span>
            <span className="faint small">· keep suggestion: {g.why}</span>
          </div>
          {g.tracks.map((t) => <DupRow key={t.id} t={t} removing={rm.has(t.id)} isSuggested={t.id === g.keep} onToggle={(r) => toggle(g, t.id, r)} onOpenDna={onOpenDna} />)}
        </div>
      ))}
      {groups.length === 0 && <p className="faint small">No duplicates here.</p>}

      {log.length > 0 && (
        <div className="ogroup">
          <h3>Moved to the Trash <span className="faint small">{log.filter((l) => l.can_restore).length} restorable</span>
            {log.some((l) => l.can_restore) && <button className="btn small ghost" style={{ marginLeft: 10 }} onClick={() => restore(log.filter((l) => l.can_restore).map((l) => l.id))}>Restore all</button>}
          </h3>
          {log.slice(0, 50).map((l) => (
            <div key={l.id} className="dupt" style={{ gridTemplateColumns: "130px minmax(0,1fr) 80px 90px" }}>
              <span className="mono small faint">{l.trashed_at.slice(0, 16)}</span>
              <span className="ell small mono" title={l.path}>{l.path.replace(/^.*?DJ Library\//, "")}</span>
              <span className="mono small faint">{fmtSize(l.size)}</span>
              {l.can_restore ? <button className="btn small" onClick={() => restore([l.id])}>Restore</button>
                : <span className="faint small">{l.restored_at ? "restored" : l.back ? "back in place" : "Trash emptied"}</span>}
            </div>
          ))}
        </div>
      )}

      {versions.length > 0 && (
        <div className="ogroup">
          <h3>Versions of the same track <span className="faint small">{versions.length}</span></h3>
          <p className="faint small">Same artist and title once mix/edit suffixes are removed, but different audio (different mixes or edits). Shown for reference; not offered for removal.</p>
          {versions.map((g, i) => (
            <div key={i} className="dupgroup">
              {g.similarity != null && <span className="faint small mono">sound similarity {g.similarity.toFixed(3)}{g.verdict ? ` · ${g.verdict}` : ""}</span>}
              {g.tracks.map((t) => <BriefRow key={t.id} t={t} onOpenDna={onOpenDna} />)}
            </div>
          ))}
        </div>
      )}

      {plan && (
        <div className="modal-back" onClick={() => !busy && setPlan(null)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <h2>Move {plan.files} file{plan.files === 1 ? "" : "s"} to the Trash?</h2>
            <p className="dim small">
              {fmtSize(plan.bytes)} · the files go to the macOS Trash and can be restored from this screen until you empty it. Sets, crates, rating, tags and hot cues move to the copy you keep.
              The database is backed up first.
            </p>
            {plan.in_rekordbox > 0 && (
              <p className="warn-t small">{plan.in_rekordbox} of these are in your Rekordbox collection. Rekordbox will show them as missing: relink them to the kept file in Rekordbox, or remove them there. DJ Intelligence never edits Rekordbox.</p>
            )}
            {plan.items.map((i) => (
              <div key={i.id} className="plan-item">
                <div className="mono small"><span className="err">✕</span> {i.rel_path} <span className="faint">{fmtSize(i.size)}</span></div>
                <div className="mono small dim">  keep → {i.keep.rel_path}</div>
                {i.warnings.map((w) => <div key={w} className="small warn-t">  {w}</div>)}
              </div>
            ))}
            <div className="actions">
              <button className="btn" disabled={busy} onClick={() => setPlan(null)}>Cancel</button>
              <button className="btn primary" disabled={busy} onClick={go}>{busy ? "Moving…" : `Move ${plan.files} to Trash`}</button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
