import { useEffect, useRef, useState } from "react";
import { api, artworkUrl, audioUrl, CueState, MoodAxis, TrackDetail, TrackDNA as DNA, TrackRow } from "../api";
import { fmtTime, keyName, pct } from "../format";
import Timeline, { SECTION_COLORS } from "../components/Timeline";
import HotCues from "../components/HotCues";
import { QualityDetail } from "../components/Quality";
import { Stars, TagEditor } from "../components/UserControls";
import { C, rgba } from "../theme";

export const AXES: [string, string][] = [
  ["darkness", "Darkness"], ["brightness", "Brightness"], ["melancholy", "Melancholy"], ["euphoria", "Euphoria"],
  ["tension", "Tension"], ["warmth", "Warmth"], ["aggression", "Aggression"], ["mystery", "Mystery"],
  ["emotional_depth", "Depth"], ["hypnotic", "Hypnotic"], ["sensuality", "Sensuality"], ["playfulness", "Playfulness"],
  ["cinematic", "Cinematic"],
];
const VOCALS = ["instrumental", "vocal samples", "full vocals", "spoken word", "chants", "chopped vocals"];

function Conf({ v, label }: { v: number; label?: string }) {
  const level = v >= 0.75 ? "high" : v >= 0.5 ? "medium" : "low";
  return <span className={"conf " + level} title={`${label ?? "confidence"} ${Math.round(v * 100)}%`}>{level}</span>;
}

function Edit({ value, display, onSave, overridden, placeholder, width = 70 }: { value: string; display: React.ReactNode; onSave: (v: string | null) => Promise<void>; overridden: boolean; placeholder?: string; width?: number }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(value);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => setDraft(value), [value]);
  const commit = async (v: string | null) => {
    try {
      await onSave(v);
      setErr(null);
      setEditing(false);
    } catch (e) {
      setErr((e as Error).message);
    }
  };
  if (editing)
    return (
      <span className="edit-inline">
        <input autoFocus style={{ width }} value={draft} placeholder={placeholder} onFocus={(e) => e.target.select()} onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") commit(draft); if (e.key === "Escape") { setEditing(false); setErr(null); } }} onBlur={() => !err && setEditing(false)} />
        {err && <span className="err small">{err}</span>}
      </span>
    );
  return (
    <span className="edit-value" onClick={() => setEditing(true)} title="Click to correct">
      {display}
      {overridden && (
        <>
          <span className="edited" title="Your correction (analysis kept underneath)">●</span>
          <button className="revert" onClick={(e) => { e.stopPropagation(); commit(null); }}>revert</button>
        </>
      )}
    </span>
  );
}

function Radar({ axes, onPick, picked }: { axes: { label: string; v: number | null; id?: string }[]; onPick?: (id: string) => void; picked?: string | null }) {
  const R = 88, cx = 160, cy = 118;
  const n = axes.length;
  const pt = (i: number, r: number) => [cx + r * Math.sin((2 * Math.PI * i) / n), cy - r * Math.cos((2 * Math.PI * i) / n)];
  const poly = axes.map((a, i) => pt(i, R * Math.max(0.02, a.v ?? 0)).join(",")).join(" ");
  return (
    <svg width={320} height={240} className="radar">
      {[0.25, 0.5, 0.75, 1].map((r) => (
        <polygon key={r} points={axes.map((_, i) => pt(i, R * r).join(",")).join(" ")} fill="none" stroke={C.grid} />
      ))}
      {axes.map((a, i) => {
        const [x, y] = pt(i, R);
        const [lx, ly] = pt(i, R + 16);
        return (
          <g key={a.label}>
            <line x1={cx} y1={cy} x2={x} y2={y} stroke={C.grid} />
            <text x={lx} y={ly} textAnchor={Math.abs(lx - cx) < 8 ? "middle" : lx > cx ? "start" : "end"} dominantBaseline="middle"
              className={(a.v == null ? "radar-l na" : "radar-l") + (onPick ? " clickable" : "") + (picked && picked === a.id ? " picked" : "")}
              onClick={() => a.id && onPick?.(a.id)}>{a.label}</text>
          </g>
        );
      })}
      <polygon points={poly} fill={rgba(C.lime, 0.16)} stroke={C.lime} strokeWidth={1.4} />
    </svg>
  );
}

function Bar({ v, label, note }: { v: number | null | undefined; label: string; note?: string }) {
  return (
    <div className="mbar">
      <span className="mbar-l">{label}</span>
      <span className="bar"><span style={{ width: `${Math.round((v ?? 0) * 100)}%` }} /></span>
      <span className="mono small dim">{v == null ? "—" : Math.round(v * 100)}</span>
      {note && <span className="faint small">{note}</span>}
    </div>
  );
}

function Picker({ onPick }: { onPick: (id: number) => void }) {
  const [q, setQ] = useState("");
  const [rows, setRows] = useState<TrackRow[]>([]);
  useEffect(() => {
    const t = setTimeout(() => api.tracks({ q, sort: "artist" }).then((r) => setRows(r.tracks.filter((x) => x.analysed).slice(0, 60))), 120);
    return () => clearTimeout(t);
  }, [q]);
  return (
    <div className="page">
      <h1 className="page-title">Track DNA</h1>
      <p className="page-sub">Pick a track to see its structure, energy, mix points and hot cues. You can also double-click any track in the Library.</p>
      <input className="picker-search" autoFocus placeholder="Search analysed tracks…" value={q} onChange={(e) => setQ(e.target.value)} />
      <div className="picker-list">
        {rows.map((r) => (
          <button key={r.id} className="picker-row" onClick={() => onPick(r.id)}>
            <span className="strong">{r.title}</span><span className="dim">{r.artist}</span>
            <span className="mono small dim">{r.bpm?.toFixed(1)} · {r.key} · E{r.energy?.toFixed(1)} D{r.drive?.toFixed(1)}</span>
          </button>
        ))}
        {rows.length === 0 && <p className="faint">No analysed tracks match. Analysis runs from the Overview page.</p>}
      </div>
    </div>
  );
}

function AxisDetail({ id, label, axis, override, onSave }: { id: string; label: string; axis: MoodAxis | undefined; override: string | undefined; onSave: (v: string | null) => Promise<void> }) {
  const v = override != null ? parseFloat(override) : axis?.value;
  return (
    <div className="axis-detail">
      <div className="axis-head">
        <span className="strong">{label}</span>
        <span className="mono"><Edit value={v?.toFixed(1) ?? ""} display={v?.toFixed(1) ?? "—"} overridden={override != null} onSave={onSave} width={44} /></span>
        {axis && <Conf v={axis.confidence} label={`${label} confidence`} />}
      </div>
      {axis ? (
        <>
          <table className="inputs mono small">
            <tbody>
              {axis.inputs.map((i) => (
                <tr key={i.input}>
                  <td>{i.inverted ? "less " : ""}{i.input}</td>
                  <td className="faint">×{i.weight}</td>
                  <td><span className="bar thin"><span style={{ width: `${Math.round((i.inverted ? 1 - i.percentile : i.percentile) * 100)}%` }} /></span></td>
                  <td className="dim">{Math.round(i.percentile * 100)}th pct</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="faint small">{id === "hypnotic" ? "Mixes measured repetition with model tags. " : ""}Each input is ranked against your library; the axis is their weighted mean, ranked again to 1–10. Model estimates: correct them when they are wrong.</p>
        </>
      ) : <p className="faint small">Needs the model stage (Overview → Audio analysis).</p>}
    </div>
  );
}

export default function TrackDNA({ trackId, onPick, onBack, backLabel = "Library", onFindSimilar }: { trackId: number | null; onPick: (id: number) => void; onBack: () => void; backLabel?: string; onFindSimilar?: (id: number) => void }) {
  const [dna, setDna] = useState<DNA | null>(null);
  const [axis, setAxis] = useState<string | null>("darkness");
  const [profile, setProfile] = useState<"mood" | "sound">("mood");
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.metaKey && e.key === "[") { e.preventDefault(); onBack(); } };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onBack]);
  const [track, setTrack] = useState<TrackDetail | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [time, setTime] = useState(0);
  const [cueSt, setCueSt] = useState<CueState | null>(null);
  const audio = useRef<HTMLAudioElement>(null);

  useEffect(() => {
    if (trackId == null) return;
    setDna(null);
    setErr(null);
    setTime(0);
    api.track(trackId).then(setTrack);
    api.trackDna(trackId).then(setDna).catch((e) => setErr(e.message));
    setCueSt(null);
    api.cues(trackId).then(setCueSt).catch(() => undefined);
    api.opened(trackId).catch(() => undefined);
  }, [trackId]);
  const reloadDna = () => trackId != null && api.trackDna(trackId).then(setDna);

  if (trackId == null) return <Picker onPick={onPick} />;
  if (err) return <div className="page"><h1 className="page-title">Track DNA</h1><div className="notice muted">{err}. Analysis runs from the Overview page; new tracks are analysed automatically after each scan.</div><button className="btn" onClick={onBack}>← Back to {backLabel}</button></div>;
  if (!dna || !track) return <div className="page"><p className="faint">Loading…</p></div>;

  const a = dna.analysis;
  const d = dna.dna;
  const ov = dna.overrides;
  const save = (field: string) => async (v: string | null) => setDna(await api.setAnalysisOverride(track.id, field, v));
  const bpm = ov.bpm ? parseFloat(ov.bpm) : a.bpm;
  const key = ov.key ?? a.key;
  const energy = ov.energy ? parseFloat(ov.energy) : d?.energy;
  const drive = ov.drive ? parseFloat(ov.drive) : d?.drive;
  const tagBpmDiff = track.tag_bpm != null && Math.abs(track.tag_bpm - a.bpm) > 0.5;
  const art = artworkUrl(track.artwork_id);
  const g = d?.groove;
  const tx = d?.texture;
  const swingAxis = g?.swing != null ? Math.min(1, Math.max(0, (g.swing - 0.25) / 0.09)) : null;
  const mood = d?.mood ?? null;
  const moodRadar = AXES.map(([id, label]) => {
    const o = ov[`mood:${id}`];
    const v = o != null ? parseFloat(o) : mood?.[id]?.value;
    return { id, label, v: v != null ? (v - 1) / 9 : null };
  });
  const vocal = ov.vocal ?? d?.vocal?.class ?? null;
  const style = ov.style ?? d?.style?.primary ?? null;
  const radar = [
    { label: "Energy", v: energy != null ? (energy - 1) / 9 : null },
    { label: "Drive", v: drive != null ? (drive - 1) / 9 : null },
    { label: "Density", v: g?.percentiles.onset_rate ?? null },
    { label: "Percussive", v: g?.percentiles.perc_ratio ?? null },
    { label: "Swing", v: swingAxis },
    { label: "Brightness", v: tx?.brightness ?? null },
    { label: "Low end", v: tx?.low_weight ?? null },
    { label: "Dynamics", v: tx?.dynamics ?? null },
  ];

  return (
    <div className="page dna">
      <header className="dna-head">
        {art ? <img src={art} className="dna-art" alt="" /> : <div className="dna-art nocover" />}
        <div className="dna-titles">
          <div className="dna-eyebrow"><button className="backlink" onClick={onBack} title="Back (⌘[)">← {backLabel}</button><span className="eyebrow">Track DNA</span></div>
          <h1 className="page-title tight">{track.e_title}</h1>
          <div className="dna-artist">{track.e_artist}</div>
          <audio ref={audio} className="player wide" controls preload="metadata" src={audioUrl(track.id)} onTimeUpdate={(e) => setTime(e.currentTarget.currentTime)} />
        </div>
        <div className="dna-figs">
          <div className="dfig">
            <div className="dfig-l">BPM <Conf v={a.bpm_confidence} /></div>
            <div className="dfig-n"><Edit value={bpm.toFixed(2)} display={bpm.toFixed(2)} overridden={"bpm" in ov} onSave={save("bpm")} /></div>
            <div className="dfig-s">
              alt <button className="link" onClick={() => save("bpm")(a.bpm_half.toFixed(2))}>{a.bpm_half.toFixed(1)}</button> / <button className="link" onClick={() => save("bpm")(a.bpm_double.toFixed(2))}>{a.bpm_double.toFixed(1)}</button>
              {tagBpmDiff && <span className="warn-t" title="BPM written in the file tag by other software"> · tag {track.tag_bpm}</span>}
            </div>
          </div>
          <div className="dfig">
            <div className="dfig-l">Key <Conf v={a.key_confidence} /></div>
            <div className="dfig-n"><Edit value={key ?? ""} display={<>{key ?? "—"} <span className="dim">{keyName(key)}</span></>} overridden={"key" in ov} onSave={save("key")} placeholder="8A / Am" /></div>
            <div className="dfig-s">{a.key_alt ? <>alt {a.key_alt} {keyName(a.key_alt)} · {a.key_agreement}</> : "both profiles agree"}{track.tag_key ? <span className="faint"> · tag {track.tag_key}</span> : null}</div>
          </div>
          <div className="dfig">
            <div className="dfig-l">Energy</div>
            <div className="dfig-n"><Edit value={energy?.toFixed(1) ?? ""} display={energy?.toFixed(1) ?? "—"} overridden={"energy" in ov} onSave={save("energy")} /></div>
            <div className="dfig-s">avg {d?.energy_avg.toFixed(1)} · peak {d?.energy_peak.toFixed(1)}</div>
          </div>
          <div className="dfig">
            <div className="dfig-l">Drive</div>
            <div className="dfig-n accent"><Edit value={drive?.toFixed(1) ?? ""} display={drive?.toFixed(1) ?? "—"} overridden={"drive" in ov} onSave={save("drive")} /></div>
            <div className="dfig-s">{g?.labels.slice(0, 2).map((l) => l.label).join(" · ")}</div>
          </div>
        </div>
      </header>

      <div className="dna-character">
        <div className="char-item">
          <span className="dfig-l">Style</span>
          <Edit value={style ?? ""} display={<span className="strong">{style ?? "—"}</span>} overridden={"style" in ov} onSave={save("style")} width={150} placeholder="e.g. Hypnotic Techno" />
          {d?.style && !("style" in ov) && (
            <span className="faint small"> {Math.round(d.style.primary_p * 100)}%{d.style.secondary.length ? " · " + d.style.secondary.map((x) => `${x.style} ${Math.round(x.p * 100)}%`).join(" · ") : ""}</span>
          )}
          {d?.style && <span className="info" title={d.style.basis}>ⓘ</span>}
        </div>
        <div className="char-item">
          <span className="dfig-l">Vocals</span>
          <select className={"vocal-sel" + ("vocal" in ov ? " overridden" : "")} value={vocal ?? ""} onChange={(e) => save("vocal")(e.target.value || null)}>
            {!vocal && <option value="">not analysed</option>}
            {VOCALS.map((v) => <option key={v} value={v}>{v}</option>)}
          </select>
          {"vocal" in ov && <button className="revert" onClick={() => save("vocal")(null)}>revert</button>}
          {d?.vocal?.fraction != null && <span className="faint small"> voice in {Math.round(d.vocal.fraction * 100)}% · longest {Math.round(d.vocal.longest_s ?? 0)} s{d.vocal.female != null ? ` · ${d.vocal.female > 0.6 ? "female" : d.vocal.female < 0.4 ? "male" : "mixed"} voice` : ""}</span>}
          {d?.vocal && <span className="info" title={d.vocal.basis}>ⓘ</span>}
        </div>
        <div className="char-item">
          <span className="dfig-l">Rating</span>
          <Stars value={dna.user?.rating ?? null} onChange={async (r) => { await api.setRating(track.id, r); reloadDna(); }} />
        </div>
        <div className="char-item grow">
          <span className="dfig-l">Tags</span>
          <TagEditor trackIds={[track.id]} current={dna.user?.tags ?? []} onChanged={reloadDna} />
        </div>
        {onFindSimilar && <button className="btn" onClick={() => onFindSimilar(track.id)}>Find similar →</button>}
      </div>

      <Timeline dna={dna} voice={dna.ml?.voice_curve ?? null} time={time} hotCues={cueSt?.hot} onSeek={(t) => { if (audio.current) { audio.current.currentTime = t; audio.current.play(); } setTime(t); }} />

      <HotCues trackId={track.id} dna={dna} audio={audio} st={cueSt} setSt={setCueSt} />

      <div className="dna-grid">
        <section className="panel">
          <div className="panel-head"><h2>Structure</h2><span className="faint small">heuristic · downbeat confidence {pct(a.downbeat_confidence)}</span></div>
          <table className="segtable mono small">
            <thead><tr><th></th><th>section</th><th>start</th><th>bars</th><th>energy</th><th>drive</th><th>kick</th></tr></thead>
            <tbody>
              {dna.segments.map((s) => (
                <tr key={s.idx} onClick={() => { if (audio.current) { audio.current.currentTime = s.start; audio.current.play(); } }}>
                  <td><i className="swatch" style={{ background: SECTION_COLORS[s.label] }} /></td>
                  <td>{s.label}</td><td>{fmtTime(s.start)}</td><td>{s.bars}</td>
                  <td>{s.energy.toFixed(1)}</td><td>{s.drive.toFixed(1)}</td><td>{Math.round(s.kick * 100)}%</td>
                </tr>
              ))}
            </tbody>
          </table>
          <h4>Mix points</h4>
          {dna.cues.map((c, i) => (
            <div key={i} className="cue-row" onClick={() => { if (audio.current) { audio.current.currentTime = c.time; audio.current.play(); } }}>
              <span className={"cue-kind " + c.kind}>{c.kind === "mix_in" ? "IN" : "OUT"}</span>
              <span className="mono small">{fmtTime(c.time)} · bar {c.bar + 1}</span>
              <span className="dim small">{c.note}</span>
            </div>
          ))}
        </section>

        <section className="panel">
          <div className="panel-head">
            <h2>{profile === "mood" ? "Emotional character" : "Sound profile"}</h2>
            <span className="seg">
              <button className={profile === "mood" ? "on" : ""} onClick={() => setProfile("mood")}>mood</button>
              <button className={profile === "sound" ? "on" : ""} onClick={() => setProfile("sound")}>measured</button>
            </span>
          </div>
          {profile === "mood" ? (
            <>
              <div className="radar-wrap"><Radar axes={moodRadar} onPick={setAxis} picked={axis} /></div>
              {!mood && <p className="faint small">Not analysed yet: the model stage runs from the Overview page. Nothing is shown until it has run.</p>}
              {axis && <AxisDetail id={axis} label={AXES.find(([i]) => i === axis)![1]} axis={mood?.[axis]} override={ov[`mood:${axis}`]} onSave={save(`mood:${axis}`)} />}
              <p className="faint small">Click an axis name for its inputs. 1–10 is relative to your library.</p>
            </>
          ) : (
            <>
              <div className="radar-wrap"><Radar axes={radar} /></div>
              <p className="faint small">Measured from the audio; library percentiles.</p>
            </>
          )}
          {dna.ml && dna.ml.moodtheme_top.length > 0 && (
            <>
              <h4>Model tags</h4>
              <div className="labels">{dna.ml.moodtheme_top.filter(([, p]) => p >= 0.05).map(([t, p]) => <span key={t} className="tag-label" title="MTG-Jamendo mood/theme model">{t} <span className="faint">{Math.round(p * 100)}</span></span>)}</div>
            </>
          )}
        </section>

        <section className="panel">
          <div className="panel-head"><h2>Drive</h2><span className="mono dim">{drive?.toFixed(1)}</span></div>
          {d && Object.entries(d.components.drive).map(([k, v]) => (
            <Bar key={k} v={v} label={{ kick_coverage: "Kick consistency", pulse_clarity: "Pulse clarity", onset_rate: "Rhythmic density", bass_fill: "Bass movement", perc_ratio: "Percussiveness", bpm: "Tempo" }[k] ?? k} note={`×${d.components.drive_weights[k]}`} />
          ))}
          <p className="faint small">Bars show the library percentile of each component; weights in grey.</p>
          <h4>Groove</h4>
          <div className="labels">
            {g?.labels.map((l) => <span key={l.label} className="tag-label" title={l.basis}>{l.label}</span>)}
          </div>
          <div className="kvgrid mono small">
            <span>swing</span><span>{g?.swing?.toFixed(3) ?? "—"} <span className="faint">(0.25 straight · 0.33 shuffle)</span></span>
            <span>kick bars</span><span>{pct(g?.kick_coverage)}</span>
            <span>pulse clarity</span><span>{g?.pulse_clarity.toFixed(2)}</span>
            <span>events/s</span><span>{g?.onset_rate.toFixed(1)}</span>
          </div>
        </section>

        <section className="panel">
          <div className="panel-head"><h2>Technical</h2></div>
          <div className="kvgrid mono small">
            <span>BPM (fitted grid)</span><span>{a.bpm.toFixed(3)} <span className="faint">tracker {a.bpm_raw.toFixed(2)}</span></span>
            <span>grid</span><span>{pct(a.grid_coverage)} of beats on grid · jitter {a.grid_jitter_ms.toFixed(1)} ms{a.grid_shift_ms ? ` · phase corrected ${a.grid_shift_ms > 0 ? "+" : ""}${Math.round(a.grid_shift_ms)} ms to the kick` : ""}</span>
            <span>tempo</span><span className={a.tempo_stable ? "" : "warn-t"}>{a.tempo_stable ? "constant" : `drifts ${a.tempo_drift?.toFixed(2)} BPM`}</span>
            <span>key</span><span>{a.key} {a.key_name} · strength {a.key_strength.toFixed(2)}</span>
            <span>2nd profile</span><span>{a.key_alt ? `${a.key_alt} ${a.key_alt_name} (${a.key_agreement})` : "agrees"}</span>
            <span>lossless check</span><span className="sans"><QualityDetail trackId={track.id} /></span>
            <span>loudness</span><span>{a.lufs.toFixed(1)} LUFS · range {a.lra.toFixed(1)} LU · peak {a.peak_db.toFixed(1)} dBFS</span>
            <span>texture</span><span>{tx?.labels.map((l) => l.label).join(" · ")}</span>
            <span>length</span><span>{fmtTime(a.duration)} · {a.n_bars} bars</span>
            <span>analysed</span><span className="faint">{a.analyzed_at.slice(0, 16)} · v{a.analysis_version} · {d?.model_version} · {a.seconds.toFixed(1)} s</span>
            {dna.ml && <><span>models</span><span className="faint">{dna.ml.ml_version} · valence {dna.ml.valence.toFixed(1)} · arousal {dna.ml.arousal.toFixed(1)} (1–9) · danceability {pct(dna.ml.danceability)} · {dna.ml.seconds.toFixed(1)} s</span></>}
          </div>
          {d && <p className="faint small">{d.confidence.note}.</p>}
        </section>
      </div>
    </div>
  );
}
