import { JSX, useCallback, useEffect, useState } from "react";
import {
  api, BackupFile, ExportRecord, ExportResult, ExportSource, pickSave, pickXml, RbPlaylist, RbPlaylistTrack, RbSummary,
  Recovery, UsbCheck, UsbJob, UsbVolume,
} from "../api";

const pct = (x: number | null | undefined) => (x == null ? "–" : `${Math.round(x * 100)}%`);
const mb = (b?: number) => (b == null ? "–" : b > 2e9 ? `${(b / 1e9).toFixed(1)} GB` : `${Math.round(b / 1e6)} MB`);
const ms = (x: number) => `${x > 0 ? "+" : ""}${x.toFixed(0)} ms`;

export default function Export({ active, onChanged }: { active: boolean; onChanged: () => void }) {
  const [sources, setSources] = useState<ExportSource[]>([]);
  const [dir, setDir] = useState("");
  const [history, setHistory] = useState<ExportRecord[]>([]);
  const reload = useCallback(async () => {
    const [s, h] = await Promise.all([api.exportSources(), api.exportHistory()]);
    setSources(s.sources);
    setDir(s.dir);
    setHistory(h.exports);
  }, []);
  useEffect(() => { if (active) reload().catch(() => {}); }, [active, reload]);

  return (
    <div className="page export">
      <h1 className="page-title">Rekordbox &amp; USB</h1>
      <p className="page-sub">
        Bring in your Rekordbox playlists and cues, send sets back as an XML file you import yourself, and prepare USB sticks.
        Rekordbox's own database is never written, and no export overwrites an existing file.
      </p>
      <RekordboxImport onChanged={() => { reload(); onChanged(); }} />
      <XmlExport sources={sources} dir={dir} onDone={reload} />
      <UsbPrep sources={sources} onDone={reload} />
      <Backups />
      <History items={history} />
    </div>
  );
}

// ------------------------------------------------------------------ import ---
function RekordboxImport({ onChanged }: { onChanged: () => void }) {
  const [s, setS] = useState<RbSummary | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [pls, setPls] = useState<RbPlaylist[]>([]);
  const [open, setOpen] = useState<string | null>(null);
  const [rows, setRows] = useState<RbPlaylistTrack[]>([]);
  const [made, setMade] = useState<Record<string, string>>({});
  const load = useCallback(async () => {
    const r = await api.rekordbox();
    setS(r);
    if (r.imported) setPls((await api.rekordboxPlaylists()).playlists);
  }, []);
  useEffect(() => { load().catch((e) => setErr(String(e.message ?? e))); }, [load]);

  const run = async (source: "master.db" | "xml") => {
    setErr(null);
    let path: string | undefined;
    if (source === "xml") {
      const p = await pickXml();
      if (!p) return;
      path = p;
    }
    setBusy(true);
    try {
      setS(await api.rekordboxImport(source, path));
      setPls((await api.rekordboxPlaylists()).playlists);
      onChanged();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  const toggle = async (id: string) => {
    if (open === id) { setOpen(null); return; }
    setOpen(id);
    setRows((await api.rekordboxPlaylist(id)).tracks);
  };
  const crate = async (p: RbPlaylist) => {
    try {
      const r = await api.rekordboxToCrate(p.rb_id);
      setMade({ ...made, [p.rb_id]: `crate “${r.crate.name}” · ${r.tracks} tracks` });
      onChanged();
    } catch (e) { setErr((e as Error).message); }
  };
  const c = s?.compare;
  const last = s?.last;
  const byParent = (pid: string | null): RbPlaylist[] => pls.filter((p) => p.parent_id === pid);
  const tree = (pid: string | null, depth: number): JSX.Element[] =>
    byParent(pid).flatMap((p) => [
      <div key={p.rb_id} className={"rbpl" + (p.kind === "folder" ? " folder" : "")} style={{ paddingLeft: 8 + depth * 16 }}>
        {p.kind === "folder" ? <span className="rbpl-name">▾ {p.name}</span> : (
          <button className="rbpl-name" onClick={() => toggle(p.rb_id)}>{open === p.rb_id ? "▾" : "▸"} {p.name}</button>
        )}
        {p.kind !== "folder" && (
          <>
            <span className="mono faint">{p.matched}/{p.n} in library{p.kind === "smart" ? " · smart (rules not imported)" : ""}</span>
            {made[p.rb_id] ? <span className="mono ok-t">{made[p.rb_id]}</span> : (
              <button className="btn small" disabled={!p.matched} onClick={() => crate(p)}>Make crate</button>
            )}
          </>
        )}
      </div>,
      ...(open === p.rb_id ? [
        <table key={p.rb_id + "-t"} className="segtable rbtracks" style={{ marginLeft: 24 + depth * 16 }}>
          <tbody>{rows.map((r) => (
            <tr key={r.position} className={r.track_id ? "" : "faint"}>
              <td className="mono faint">{r.position + 1}</td><td>{r.artist}</td><td>{r.title}</td>
              <td className="mono">{r.bpm?.toFixed(2) ?? ""}</td><td className="mono">{r.key ?? ""}</td>
              <td className="mono faint">{r.track_id ? "" : "not in this library"}</td>
            </tr>))}</tbody>
        </table>] : []),
      ...(p.kind === "folder" ? tree(p.rb_id, depth + 1) : []),
    ]);

  return (
    <section className="panel">
      <div className="panel-head">
        <h2>Rekordbox library</h2>
        <span className="mono faint">read-only</span>
        <div className="actions">
          <button className="btn primary" disabled={busy || !s?.master_exists} onClick={() => run("master.db")}
                  title={s?.default_master}>{busy ? "Reading…" : last ? "Import again" : "Import from Rekordbox"}</button>
          <button className="btn" disabled={busy} onClick={() => run("xml")}>Import rekordbox.xml…</button>
        </div>
      </div>
      {err && <p className="err small">{err}</p>}
      {s && !s.imported && (
        <p className="dim small">
          {s.master_exists
            ? <>Found Rekordbox's library at <span className="mono">{s.default_master}</span>. Importing copies it into this app's data folder and reads the copy, so the original is never opened for writing. Rekordbox can stay open.</>
            : <>No Rekordbox 6/7 library found on this Mac. Export one from Rekordbox (File › Export Collection in xml format) and import the XML.</>}
        </p>
      )}
      {last && c && (
        <>
          <div className="rbstats">
            <div><b>{last.matched}</b><span>of {last.tracks} Rekordbox tracks matched to this library</span></div>
            <div><b>{last.playlists}</b><span>playlists</span></div>
            <div><b>{last.cues}</b><span>cue points</span></div>
            <div><b>{last.grids}</b><span>beat grids</span></div>
          </div>
          <p className="faint small mono">
            {last.source === "master.db" ? "Rekordbox database (copy)" : "rekordbox.xml"} · {last.imported_at} · read from {last.snapshot_path ?? last.source_path}
          </p>
          <h4>Our analysis against Rekordbox's</h4>
          <table className="segtable cmp">
            <tbody>
              <tr><td>BPM</td><td className="mono">{c.bpm.equal}/{c.bpm.n} agree within 0.5</td>
                <td className="dim small">{c.bpm.half_double ? `${c.bpm.half_double} more at half or double tempo` : ""}</td></tr>
              <tr><td>Key</td><td className="mono">{c.key.equal}/{c.key.n} identical</td>
                <td className="dim small">Rekordbox's keys stay separate; yours are not changed.</td></tr>
              {c.grid && (
                <>
                  <tr><td>Beat grid</td><td className="mono">{pct(c.grid.within_10ms)} within 10 ms · {pct(c.grid.within_20ms)} within 20 ms</td>
                    <td className="dim small">typical offset {ms(c.grid.median_ms)}, 80% between {ms(c.grid.p10_ms)} and {ms(c.grid.p90_ms)}</td></tr>
                  <tr><td>Bar start</td><td className="mono">{pct(c.grid.downbeats_agree)} agree</td>
                    <td className="dim small">share of tracks where our bar 1 is also Rekordbox's beat 1</td></tr>
                </>
              )}
            </tbody>
          </table>
          {c.grid && c.grid.within_20ms < 0.9 && (
            <p className="warn-t small">
              Our beat grids often sit away from Rekordbox's. Exported cue points are therefore placed on Rekordbox's grid for every
              imported track, and exporting our grid stays off by default.
            </p>
          )}
          {last.notes.map((n) => <p key={n} className="dim small">{n}</p>)}
          {!!s.unmatched_count && (
            <details className="small"><summary className="dim">{s.unmatched_count} Rekordbox tracks aren't in this library</summary>
              <ul className="mono faint">{s.unmatched!.map((u) => <li key={u.path}>{u.path}</li>)}</ul>
            </details>
          )}
          {pls.length > 0 && <><h4>Playlists</h4><div className="rbtree">{tree(null, 0)}</div></>}
        </>
      )}
    </section>
  );
}

// ------------------------------------------------------------------ export ---
function SourcePicker({ sources, chosen, onChange, multi }: { sources: ExportSource[]; chosen: string[]; onChange: (s: string[]) => void; multi: boolean }) {
  if (!sources.length) return <p className="dim small">No sets or crates yet. Build a set in Set Architect or make a crate in Explorer.</p>;
  return (
    <div className="srcpick">
      {sources.map((s) => (
        <label key={s.source} className={"src" + (chosen.includes(s.source) ? " on" : "")}>
          <input type={multi ? "checkbox" : "radio"} checked={chosen.includes(s.source)}
                 onChange={(e) => onChange(multi ? (e.target.checked ? [...chosen, s.source] : chosen.filter((x) => x !== s.source)) : [s.source])} />
          <span className="src-kind mono">{s.kind}</span>
          <span>{s.name}</span>
          <span className={"mono " + (s.count === 0 ? "warn-t" : "faint")}>{s.count ?? "…"}</span>
        </label>
      ))}
      {sources.filter((s) => chosen.includes(s.source) && s.count === 0).map((s) => (
        <p key={s.source} className="warn-t small src-empty">
          “{s.name}” has no tracks yet. {s.kind === "set" ? "Place tracks in it in Set Architect first." : "Add tracks to it in the Explorer first."}
        </p>
      ))}
    </div>
  );
}

const hasTracks = (sources: ExportSource[], chosen: string[]) =>
  chosen.some((c) => (sources.find((s) => s.source === c)?.count ?? 1) !== 0);

function XmlExport({ sources, dir, onDone }: { sources: ExportSource[]; dir: string; onDone: () => void }) {
  const [chosen, setChosen] = useState<string[]>([]);
  const [bpmKey, setBpmKey] = useState(true);
  const [cues, setCues] = useState(true);
  const [grid, setGrid] = useState(false);
  const [hot, setHot] = useState(true);
  const [autoC, setAutoC] = useState(false);
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<(ExportResult & { kind: string }) | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { if (!chosen.length && sources.length) setChosen([sources[0].source]); }, [sources, chosen.length]);
  const nameOf = (s: string) => sources.find((x) => x.source === s)?.name ?? "export";

  const go = async (kind: "xml" | "m3u8") => {
    setErr(null);
    const label = chosen.length === 1 ? nameOf(chosen[0]) : `ARC ${new Date().toISOString().slice(0, 10)}`;
    const path = await pickSave(label, kind === "xml" ? ".xml" : ".m3u8", dir);
    if (!path) return;
    setBusy(true);
    try {
      const r = kind === "xml"
        ? await api.exportXml({ sources: chosen, path, bpm_key: bpmKey, cues, grid, hot_cues: hot, auto_cues: hot && autoC })
        : await api.exportM3u8(chosen[0], path);
      setRes({ ...r, kind });
      onDone();
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <section className="panel">
      <div className="panel-head">
        <h2>Export playlists</h2>
        <div className="actions">
          <button className="btn primary" disabled={busy || !hasTracks(sources, chosen)} onClick={() => go("xml")}>Rekordbox XML…</button>
          <button className="btn" disabled={busy || chosen.length !== 1 || !hasTracks(sources, chosen)} title={chosen.length !== 1 ? "M3U8 holds one playlist: choose one" : "A plain track list: no cues, BPM or key"} onClick={() => go("m3u8")}>M3U8…</button>
        </div>
      </div>
      <SourcePicker sources={sources} chosen={chosen} onChange={setChosen} multi />
      <div className="xopts">
        <label><input type="checkbox" checked={bpmKey} onChange={(e) => setBpmKey(e.target.checked)} /> Write our BPM and key
          <span className="faint small"> (otherwise Rekordbox's own analysis is shown)</span></label>
        <label><input type="checkbox" checked={cues} onChange={(e) => setCues(e.target.checked)} /> Memory cues at each set's mix-out / mix-in points
          <span className="faint small"> (from the Transition Lab plans, on Rekordbox's grid where imported)</span></label>
        <label><input type="checkbox" checked={hot} onChange={(e) => setHot(e.target.checked)} /> Your hot cues A–H
          <span className="faint small"> (set in Track DNA, with their names and colours; the cues, loops and grid you have in Rekordbox are kept too)</span></label>
        <label className="sub"><input type="checkbox" checked={hot && autoC} disabled={!hot} onChange={(e) => setAutoC(e.target.checked)} /> Automatic hot cues for tracks without cues of your own
          <span className="faint small"> (intro, kick in, breakdown, build-up, drop, mix out, outro; from the structure analysis, saved in ARC so you can check and edit them in Track DNA)</span></label>
        <label><input type="checkbox" checked={grid} onChange={(e) => setGrid(e.target.checked)} /> Our beat grid
          <span className="warn-t small"> not recommended: our grids are often tens of ms off Rekordbox's. Rekordbox analyses the grid itself when this is off.</span></label>
      </div>
      {err && <p className="err small">{err}</p>}
      {res && (
        <div className="xres">
          <p><span className="ok-t">Written</span> <span className="mono">{res.path}</span>{" "}
            <button className="btn small ghost" onClick={() => api.revealExport(res.path)}>Show in Finder</button></p>
          <p className="dim small">{res.tracks} tracks{res.cues != null ? ` · ${res.cues} cue points` : ""}{res.hot_cues ? ` · ${res.hot_cues} hot cues` : ""}{res.auto_cues ? ` (${res.auto_cues.cues} placed automatically on ${res.auto_cues.tracks} track${res.auto_cues.tracks === 1 ? "" : "s"}${res.auto_cues.skipped_with_own_cues ? `; ${res.auto_cues.skipped_with_own_cues} kept your own cues` : ""}${res.auto_cues.not_analysed ? `; ${res.auto_cues.not_analysed} not analysed` : ""})` : ""}{res.grids ? ` · ${res.grids} grids` : ""}
            {res.backup ? <> · the previous file was kept as <span className="mono">{res.backup}</span></> : null}</p>
          {res.missing.length > 0 && <p className="err small">{res.missing.length} file(s) are missing on disk: {res.missing.slice(0, 3).join(", ")}</p>}
          {res.notes?.map((n) => <p key={n} className="warn-t small">{n}</p>)}
          {res.kind === "xml" && (
            <ol className="howto small dim">
              <li>Rekordbox › Preferences › Advanced › Database › rekordbox xml: choose this file. (Show the “rekordbox xml” tree under View › Layout if it's hidden.)</li>
              <li>In the browser, open rekordbox xml › ARC, right-click the playlist and choose Import Playlist. New tracks come in with their cues.</li>
              <li>Tracks already in your collection keep their Rekordbox data on Import Playlist. To give them ARC's cues: back up Rekordbox (File › Library › Backup Library), open the playlist under rekordbox xml › ARC, select all its tracks (⌘A), right-click › Import To Collection. Their Rekordbox cues, loops and grid are in this file too, so they are kept{res.not_in_rekordbox_import?.length ? `, except for the ${res.not_in_rekordbox_import.length} track(s) ARC's Rekordbox import doesn't know (see above)` : ""}.</li>
            </ol>
          )}
          {res.kind === "xml" && <p className="faint small">Not yet confirmed in Rekordbox on this Mac. Check the first import against a playlist you know before relying on it.</p>}
        </div>
      )}
    </section>
  );
}

// ------------------------------------------------------------------ USB ---
function UsbPrep({ sources, onDone }: { sources: ExportSource[]; onDone: () => void }) {
  const [src, setSrc] = useState<string[]>([]);
  const [vols, setVols] = useState<UsbVolume[]>([]);
  const [vol, setVol] = useState<string>("");
  const [chk, setChk] = useState<UsbCheck | null>(null);
  const [job, setJob] = useState<UsbJob | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const refreshVols = useCallback(async () => setVols((await api.usbVolumes()).volumes), []);
  useEffect(() => { refreshVols().catch(() => {}); }, [refreshVols]);
  useEffect(() => { if (!src.length && sources.length) setSrc([sources[0].source]); }, [sources, src.length]);
  useEffect(() => {
    if (!src[0]) return;
    setChk(null);
    api.usbCheck(src[0], vol || null).then(setChk).catch((e) => setErr(e.message));
  }, [src, vol]);
  useEffect(() => {
    if (!job?.busy) return;
    const t = setInterval(async () => {
      const j = await api.usbStatus();
      setJob(j);
      if (!j.busy) onDone();
    }, 600);
    return () => clearInterval(t);
  }, [job?.busy, onDone]);
  const v = vols.find((x) => x.path === vol);
  const copy = async () => {
    setErr(null);
    try { setJob(await api.usbCopy(src[0], vol)); } catch (e) { setErr((e as Error).message); }
  };
  return (
    <section className="panel">
      <div className="panel-head">
        <h2>USB preparation</h2>
        <div className="actions">
          <select value={vol} onChange={(e) => setVol(e.target.value)}>
            <option value="">— choose a drive —</option>
            {vols.map((x) => <option key={x.path} value={x.path}>{x.name} · {x.filesystem_name} · {mb(x.free)} free</option>)}
          </select>
          <button className="btn small ghost" onClick={refreshVols}>Refresh</button>
          <button className="btn primary" disabled={!vol || !chk || !chk.tracks.length || job?.busy || v?.status === "problem" || chk.volume?.fits === false} onClick={copy}>Copy files to drive</button>
        </div>
      </div>
      <p className="dim small">
        The full Pioneer USB library (with waveforms and analysis for the players) is written by Rekordbox: import the XML above, then
        export to the drive from Rekordbox. This panel checks the files first, and can copy them with a playlist for browsing a drive's folders directly on the player.
      </p>
      <SourcePicker sources={sources} chosen={src} onChange={setSrc} multi={false} />
      {v && (
        <p className={"small " + (v.status === "problem" ? "err" : v.status === "check" ? "warn-t" : "dim")}>
          {v.name}: {v.filesystem_name}{v.internal ? " (internal disk)" : ""}. {v.fs_note ?? (v.status === "check" ? "Unknown file system: check that your player reads it." : "")}
        </p>
      )}
      {err && <p className="err small">{err}</p>}
      {chk && (
        <>
          <p className="small">
            <span className="ok-t">{chk.counts.ok} ok</span> · <span className="warn-t">{chk.counts.check} to check</span> · <span className="err">{chk.counts.problem} problems</span>
            <span className="faint"> · {mb(chk.total_bytes)}{chk.volume ? (chk.volume.fits ? " · fits on the drive" : " · does NOT fit on the drive") : ""} · profile: {chk.profile.name}</span>
          </p>
          {chk.tracks.some((t) => t.level !== "ok") && (
            <table className="segtable"><tbody>
              {chk.tracks.filter((t) => t.level !== "ok").map((t) => (
                <tr key={t.id}><td className={t.level === "problem" ? "err" : "warn-t"}>{t.level}</td><td>{t.artist} – {t.title}</td>
                  <td className="mono">{t.format} {t.sample_rate / 1000}k/{t.bit_depth}</td><td className="dim small">{t.issues.join("; ")}</td></tr>
              ))}
            </tbody></table>
          )}
        </>
      )}
      {job && (job.busy || job.dest) && (
        <div className="small">
          {job.busy ? <>Copying {job.done}/{job.total} · {mb(job.bytes)}<div className="bar"><div style={{ width: `${job.total ? (100 * (job.done ?? 0)) / job.total : 0}%` }} /></div></>
            : job.error ? <span className="err">Copy failed: {job.error}</span>
            : <span className="ok-t">Copied {job.done} files to {job.dest}{job.skipped ? ` (${job.skipped} already there)` : ""}. Playlist: {job.playlist}</span>}
        </div>
      )}
    </section>
  );
}

// ------------------------------------------------------------------ backups ---
function Backups() {
  const [list, setList] = useState<BackupFile[]>([]);
  const [check, setCheck] = useState("");
  const [dir, setDir] = useState("");
  const [rec, setRec] = useState<Recovery | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);
  const load = useCallback(async () => {
    const r = await api.backups();
    setList(r.backups); setCheck(r.check); setDir(r.dir); setRec(r.recovery);
  }, []);
  useEffect(() => { load().catch(() => {}); }, [load]);
  const now = async () => { await api.backup(); setMsg("Backup written."); load(); };
  const restore = async (b: BackupFile) => {
    if (!confirm(`Restore the library database from ${b.created ?? b.name}?\n\nEverything changed since then (sets, crates, ratings, overrides, transitions) goes back to that state. The current database is backed up first, so this can be undone by restoring that backup.`)) return;
    try {
      const r = await api.restoreBackup(b.name);
      setMsg(`Restored ${r.restored}. The state before restoring was saved as ${r.safety_backup}. Reload the app to see it everywhere.`);
      load();
    } catch (e) { setMsg((e as Error).message); }
  };
  const shown = showAll ? list : list.slice(0, 6);
  return (
    <section className="panel">
      <div className="panel-head">
        <h2>Backups</h2>
        <span className={"mono small " + (check === "ok" ? "ok-t" : "err")}>integrity: {check || "…"}</span>
        <div className="actions"><button className="btn" onClick={now}>Back up now</button></div>
      </div>
      {rec && (
        <p className="warn-t small">
          On {rec.at} the database failed its integrity check ({rec.problem}).{" "}
          {rec.restored_from ? <>It was restored from the backup of {rec.restored_backup_created}.</> : <>No good backup existed, so the app started empty.</>}{" "}
          The damaged file was kept at <span className="mono">{rec.damaged_copy}</span>.
        </p>
      )}
      <p className="dim small">
        The app backs up its own database once a day, before every schema update, before a Rekordbox import and before removing a folder, and keeps the newest 20
        in <span className="mono">{dir}</span>. A damaged database is detected at startup and restored from the newest good backup automatically.
        Analysis files and your music are not part of these backups.
      </p>
      {msg && <p className="small">{msg}</p>}
      <table className="segtable"><tbody>
        {shown.map((b) => (
          <tr key={b.name}><td className="mono">{b.created ?? "?"}</td><td className="dim">{b.reason}</td><td className="mono faint">{mb(b.size)}</td>
            <td><button className="btn small" onClick={() => restore(b)}>Restore…</button></td></tr>
        ))}
      </tbody></table>
      {list.length > 6 && <button className="btn small ghost" onClick={() => setShowAll(!showAll)}>{showAll ? "Fewer" : `All ${list.length}`}</button>}
    </section>
  );
}

function History({ items }: { items: ExportRecord[] }) {
  if (!items.length) return null;
  return (
    <section className="panel">
      <div className="panel-head"><h2>Recent exports</h2></div>
      <table className="segtable"><tbody>
        {items.map((x) => (
          <tr key={x.id}><td className="mono faint">{x.created_at}</td><td className="mono">{x.kind}</td><td>{x.name}</td>
            <td className="mono faint">{x.tracks} tracks</td>
            <td>{x.exists ? <button className="btn small ghost" onClick={() => api.revealExport(x.path)}>Show</button> : <span className="faint small">moved/deleted</span>}</td></tr>
        ))}
      </tbody></table>
    </section>
  );
}
