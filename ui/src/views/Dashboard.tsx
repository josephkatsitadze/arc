import { useEffect, useState } from "react";
import { QualityBadge, VERDICT } from "../components/Quality";
import { AnalysisStatus, api, DupGroup, QualitySummary, Verdict, Folder, pickFolder, ScanRun, ScanStatus, Stats, Validation } from "../api";
import { fmtBytes, fmtDuration, fmtHours, fmtRate } from "../format";

interface Props {
  scan: ScanStatus | null;
  analysis: AnalysisStatus | null;
  onAnalyse: (force?: boolean) => void;
  rev: number;
  onScan: (ids?: number[]) => void;
  onChanged: () => void;
  onOpenLibrary: () => void;
  onOpenDna?: (id: number) => void;
  onOpenDuplicates?: () => void;
}

export default function Dashboard({ scan, analysis, onAnalyse, rev, onScan, onChanged, onOpenLibrary, onOpenDna, onOpenDuplicates }: Props) {
  const [quality, setQuality] = useState<QualitySummary | null>(null);
  const [valid, setValid] = useState<Validation | null>(null);
  const [showValid, setShowValid] = useState(false);
  const [folders, setFolders] = useState<Folder[]>([]);
  const [stats, setStats] = useState<Stats | null>(null);
  const [dups, setDups] = useState<DupGroup[] | null>(null);
  const [history, setHistory] = useState<ScanRun[]>([]);
  const [errors, setErrors] = useState<{ id: number; path: string; scan_error: string }[]>([]);
  const [showDups, setShowDups] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [localRev, setLocalRev] = useState(0);

  useEffect(() => {
    api.folders().then(setFolders);
    api.stats().then(setStats);
    api.duplicates().then((d) => setDups(d.groups));
    api.scanHistory().then(setHistory);
    api.scanErrors().then(setErrors);
    api.validation().then(setValid);
    api.quality().then(setQuality).catch(() => undefined);
  }, [rev, localRev, analysis?.state]);

  const refresh = () => {
    setLocalRev((r) => r + 1);
    onChanged();
  };

  const add = async () => {
    setMsg(null);
    const path = await pickFolder();
    if (!path) return;
    try {
      const f = await api.addFolder(path);
      refresh();
      onScan([f.id]);
    } catch (e) {
      setMsg((e as Error).message);
    }
  };

  const remove = async (f: Folder) => {
    if (!confirm(`Remove "${f.path}" from the library?\n\nThis forgets its ${f.track_count} tracks and any edits made in this app. Files on disk are not touched. A database backup is made first.`)) return;
    await api.removeFolder(f.id);
    refresh();
  };

  const busy = !!scan?.busy;
  const pct = scan && scan.total ? Math.round((100 * scan.processed) / scan.total) : 0;
  const dupCounts = (dups ?? []).reduce<Record<string, number>>((a, g) => ((a[g.kind] = (a[g.kind] ?? 0) + 1), a), {});

  return (
    <div className="page dashboard">
      <h1 className="page-title">Overview</h1>
      <p className="page-sub">Your library at a glance, and anything that needs your attention.</p>

      {stats && stats.tracks > 0 && (
        <div className="figures">
          <Figure n={stats.tracks.toLocaleString()} label="tracks" onClick={onOpenLibrary} />
          <Figure n={fmtHours(stats.total_duration_s)} label="of music" />
          <Figure n={fmtBytes(stats.total_bytes)} label="on disk" />
          <Figure n={`${stats.analysed}`} label="analysed" warn={stats.analysis_errors > 0} />
          <Figure n={`${dups?.length ?? "…"}`} label="duplicate groups" />
          <Figure n={`${stats.errors}`} label="unreadable" warn={stats.errors > 0} />
        </div>
      )}

      {stats && stats.tracks > 0 && <Attention stats={stats} quality={quality} dups={dups?.length ?? null} analysing={!!analysis?.busy}
        onAnalyse={() => onAnalyse(false)} onDuplicates={onOpenDuplicates} />}

      <div className="grid2">
        <section className="panel">
          <div className="panel-head">
            <h2>Library folders</h2>
            <div className="actions">
              <button className="btn" onClick={add} disabled={busy}>Add folder…</button>
              <button className="btn primary" onClick={() => onScan()} disabled={busy || folders.length === 0}>Scan all</button>
            </div>
          </div>
          {msg && <div className="notice err">{msg}</div>}
          {folders.length === 0 ? (
            <p className="dim">Add the folders that hold your music (for example <span className="mono">~/Music/DJ Library</span>). Subfolders are scanned recursively. Files are opened read-only.</p>
          ) : (
            <table className="ftable">
              <tbody>
                {folders.map((f) => (
                  <tr key={f.id}>
                    <td>
                      <div className="mono">{f.path.replace(/^\/Users\/[^/]+/, "~")}</div>
                      <div className="faint small">
                        {f.online ? `${f.track_count.toLocaleString()} tracks · scanned ${f.last_scanned_at ? f.last_scanned_at.slice(0, 16) : "never"}` : "offline: drive not connected (tracks kept)"}
                      </div>
                    </td>
                    <td className="right nowrap">
                      <button className="btn ghost small" onClick={() => onScan([f.id])} disabled={busy || !f.online}>Rescan</button>
                      <button className="btn ghost small danger" onClick={() => remove(f)} disabled={busy}>Remove</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}

          {scan && scan.state !== "idle" && (
            <div className={"scan-box" + (busy ? " live" : "")}>
              <div className="scan-line">
                <span className="mono upper">{scan.state}</span>
                <span className="mono">{scan.processed.toLocaleString()} / {scan.total.toLocaleString()}</span>
                {scan.elapsed_s != null && <span className="mono faint">{scan.elapsed_s}s</span>}
                <span className="spacer" />
                {busy && <button className="btn ghost small" onClick={() => api.cancelScan()}>Cancel</button>}
              </div>
              <div className="bar big"><div style={{ width: `${busy ? pct : 100}%` }} /></div>
              <div className="scan-counts mono small">
                <span>new {scan.new}</span>
                <span>updated {scan.updated}</span>
                <span>unchanged {scan.unchanged}</span>
                <span>moved {scan.moved}</span>
                <span>missing {scan.missing}</span>
                <span className={scan.errors ? "err" : ""}>errors {scan.errors}</span>
              </div>
              {busy && scan.current && <div className="faint small mono ellipsis">{scan.current}</div>}
              {scan.offline_folders.length > 0 && <div className="notice warn">Offline, skipped: {scan.offline_folders.join(", ")}</div>}
              {scan.message && <div className="notice err">{scan.message}</div>}
            </div>
          )}
        </section>

        {stats && stats.tracks > 0 && (
          <section className="panel">
            <div className="panel-head"><h2>Library health</h2></div>
            <Meter label="Artwork" n={stats.with_artwork} of={stats.tracks} />
            <Meter label="Artist tag" n={stats.tracks - stats.without_artist} of={stats.tracks} />
            <Meter label="BPM tag (unverified)" n={stats.with_tag_bpm} of={stats.tracks} />
            <Meter label="Key tag (unverified)" n={stats.with_tag_key} of={stats.tracks} />
            <Meter label="Analysed by DJ Intelligence" n={stats.analysed} of={stats.tracks} />
            <div className="split">
              <div>
                <h4>Formats</h4>
                {stats.formats.map((f) => <Row key={f.format} k={f.format?.toUpperCase()} v={f.n} />)}
              </div>
              <div>
                <h4>Resolution</h4>
                {stats.resolutions.slice(0, 6).map((r) => <Row key={`${r.sample_rate}-${r.bit_depth}`} k={fmtRate(r.sample_rate, r.bit_depth)} v={r.n} />)}
              </div>
            </div>
            {stats.genres.length > 0 && (
              <>
                <h4>Genre tags <span className="faint">· as written in files</span></h4>
                <div className="genre-cloud">
                  {stats.genres.map((g) => <span key={g.genre} className="genre">{g.genre} <span className="faint">{g.n}</span></span>)}
                </div>
              </>
            )}
          </section>
        )}
      </div>

      {stats && stats.tracks > 0 && (
        <section className="panel">
          <div className="panel-head">
            <h2>Audio analysis</h2>
            <span className="dim small">BPM · beat grid · key · loudness · energy · drive · groove · structure · mix points</span>
            <div className="actions">
              {analysis?.busy ? (
                <button className="btn ghost small" onClick={() => api.cancelAnalysis()}>Stop after current tracks</button>
              ) : (
                <>
                  <button className="btn primary" onClick={() => onAnalyse(false)} disabled={stats.analysed >= stats.tracks}>
                    {stats.analysed >= stats.tracks ? "All tracks analysed" : stats.analysed ? `Analyse ${stats.tracks - stats.analysed} new tracks` : "Analyse library"}
                  </button>
                  {stats.analysed > 0 && <button className="btn ghost small" onClick={() => confirm("Re-analyse every track? This takes several minutes.") && onAnalyse(true)}>Re-analyse all</button>}
                </>
              )}
            </div>
          </div>
          {analysis && analysis.state !== "idle" && (
            <div className={"scan-box" + (analysis.busy ? " live" : "")}>
              <div className="scan-line">
                <span className="mono upper">{analysis.state}</span>
                <span className="mono">{analysis.done} / {analysis.total}</span>
                <span className="mono faint">{analysis.workers} cores{analysis.avg_seconds ? ` · ${analysis.avg_seconds}s per track per core` : ""}</span>
                {analysis.eta_s != null && analysis.busy && <span className="mono faint">~{Math.ceil(analysis.eta_s / 60)} min left</span>}
                <span className={"mono" + (analysis.errors ? " err" : " faint")}>errors {analysis.errors}</span>
              </div>
              <div className="bar big"><div style={{ width: `${analysis.total ? (100 * analysis.done) / analysis.total : 100}%` }} /></div>
              {analysis.busy && analysis.current && <div className="faint small mono ellipsis">{analysis.current}</div>}
              {analysis.message && <div className="notice err">{analysis.message}</div>}
            </div>
          )}
          <p className="faint small">Runs on {analysis?.workers || "all but two"} CPU cores, entirely on this Mac. Files are read-only. Energy and Drive are relative to your library and are re-calibrated after every run.</p>
          {valid && (valid.bpm.compared > 0 || valid.key.compared > 0) && (
            <>
              <h4>Check against your existing tags <span className="faint">· tags written by Rekordbox / Beatport / Mixed In Key</span></h4>
              <div className="split">
                <div>
                  <div className="kvrow mono small"><span>BPM compared</span><span>{valid.bpm.compared}</span></div>
                  {Object.entries(valid.bpm.categories).map(([k, v]) => <div key={k} className="kvrow mono small"><span>{k}</span><span className="dim">{v} · {Math.round((100 * v) / valid.bpm.compared)}%</span></div>)}
                </div>
                <div>
                  <div className="kvrow mono small"><span>Key compared</span><span>{valid.key.compared}</span></div>
                  {Object.entries(valid.key.categories).map(([k, v]) => <div key={k} className="kvrow mono small"><span>{k}</span><span className="dim">{v} · {Math.round((100 * v) / valid.key.compared)}%</span></div>)}
                </div>
              </div>
              <button className="btn ghost small" style={{ marginTop: 10 }} onClick={() => setShowValid(!showValid)}>{showValid ? "Hide" : "Show"} disagreements</button>
              {showValid && (
                <div className="dups">
                  <table className="valid-table mono small">
                    <tbody>
                      {valid.bpm.disagreements.map((r) => <tr key={"b" + r.id}><td>BPM</td><td className="ellipsis">{r.file}</td><td>tag {r.tag}</td><td>analysed {r.analysed}</td><td className="dim">{r.category}</td></tr>)}
                      {valid.key.disagreements.map((r) => <tr key={"k" + r.id}><td>Key</td><td className="ellipsis">{r.file}</td><td>tag {r.tag}</td><td>analysed {r.analysed}{r.alt ? ` / ${r.alt}` : ""}</td><td className="dim">{r.relation}</td></tr>)}
                    </tbody>
                  </table>
                  <p className="faint small">A disagreement isn't automatically an analysis error: tags are often wrong too. Listen, then correct whichever is wrong in Track DNA.</p>
                </div>
              )}
            </>
          )}
        </section>
      )}

      {quality && quality.checked > 0 && (
        <section className="panel" id="dash-lossless">
          <div className="panel-head">
            <h2>Lossless check</h2>
            <span className="dim small">
              {quality.checked} of {quality.total} checked ·{" "}
              {(["genuine", "lossy_source", "suspect", "upsampled", "padded", "inconclusive", "lossy"] as Verdict[])
                .filter((v) => quality.counts[v]).map((v) => `${quality.counts[v]} ${VERDICT[v].label.toLowerCase()}`).join(" · ")}
            </span>
          </div>
          <p className="faint small">
            Looks for the steep high-frequency cut-off that MP3/AAC encoders leave, which survives conversion to FLAC/WAV/AIFF; also upsampled
            high-res files and 24-bit files that only use 16 bits. A heuristic, not proof: a 320 kbps source can look like a mastering filter
            (marked “possibly”), and quiet or dull tracks can't be judged. Nothing is changed. Sort the Library by <i>Lossless</i> to see them in place.
          </p>
          {quality.flagged.length === 0 ? <p className="small ok-t">No problems found.</p> : (
            <div className="qlist">
              {quality.flagged.map((t) => (
                <div key={t.id} className="qrow linkrow" onClick={() => onOpenDna?.(t.id)} title={t.note + " (click for Track DNA)"}>
                  <span><QualityBadge v={t.verdict} conf={t.confidence} /></span>
                  <span className="ell small"><span className="strong">{t.artist} – {t.title}</span> <span className="faint">{t.note}</span></span>
                  <span className="mono small dim">{t.format?.toUpperCase()} {t.sample_rate ? `${t.sample_rate / 1000}k` : ""}{t.bit_depth ? `/${t.bit_depth}` : ""}{t.cutoff_hz ? ` · ${(t.cutoff_hz / 1000).toFixed(1)} kHz` : ""}</span>
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      {dups && dups.length > 0 && (
        <section className="panel">
          <div className="panel-head">
            <h2>Duplicates</h2>
            <span className="dim small">
              {dupCounts["exact audio"] ?? 0} exact audio · {dupCounts["identical file"] ?? 0} identical file · {dupCounts["probable"] ?? 0} probable
            </span>
            <div className="actions"><button className="btn ghost small" onClick={() => setShowDups(!showDups)}>{showDups ? "Hide" : "Show"}</button></div>
          </div>
          <p className="faint small">Exact = same decoded audio (FLAC checksum) or byte-identical file. Probable = same artist and title, durations within 3 s; check these yourself, as they may be different masters.
            {onOpenDuplicates && <> <button className="link" onClick={onOpenDuplicates}>Review and move extra copies to the Trash →</button></>}</p>
          {showDups && (
            <div className="dups">
              {dups.map((g, i) => (
                <div key={i} className="dup-group">
                  <span className={"dup-kind " + g.kind.replace(" ", "-")}>{g.kind}</span>
                  {g.tracks.map((t) => (
                    <div key={t.id} className="dup-row mono small">
                      <span className="ellipsis">{t.path.replace(/^.*?DJ Library\//, "")}</span>
                      <span className="faint">{t.format} · {fmtRate(t.sample_rate, t.bit_depth)} · {fmtDuration(t.duration)}</span>
                    </div>
                  ))}
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      <div className="grid2">
        {errors.length > 0 && (
          <section className="panel" id="dash-unreadable">
            <div className="panel-head"><h2>Unreadable files</h2></div>
            {errors.map((e) => (
              <div key={e.id} className="dup-row mono small"><span className="ellipsis">{e.path}</span><span className="err">{e.scan_error}</span></div>
            ))}
          </section>
        )}
        {history.length > 0 && (
          <section className="panel">
            <div className="panel-head"><h2>Scan history</h2></div>
            <table className="htable mono small">
              <thead><tr><th>started</th><th>status</th><th>seen</th><th>new</th><th>upd</th><th>moved</th><th>missing</th><th>err</th></tr></thead>
              <tbody>
                {history.map((h) => (
                  <tr key={h.id}>
                    <td>{h.started_at.slice(5, 16)}</td><td>{h.status}</td><td>{h.files_seen}</td><td>{h.files_new}</td><td>{h.files_updated}</td><td>{h.files_moved}</td><td>{h.files_missing}</td><td>{h.errors}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <button className="btn ghost small" onClick={async () => { const b = await api.backup(); setMsg(null); alert(b.path ? `Backup written:\n${b.path}` : "Nothing to back up"); }}>Back up database now</button>
          </section>
        )}
      </div>
    </div>
  );
}

/** What needs the user's attention, each with the one action that deals with it. Calm when nothing does. */
function Attention({ stats, quality, dups, analysing, onAnalyse, onDuplicates }: {
  stats: Stats; quality: QualitySummary | null; dups: number | null; analysing: boolean; onAnalyse: () => void; onDuplicates?: () => void;
}) {
  const go = (id: string) => document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });
  const lossy = quality?.counts.lossy_source ?? 0;
  const maybe = (quality?.counts.suspect ?? 0) + (quality?.counts.upsampled ?? 0) + (quality?.counts.padded ?? 0);
  const todo = stats.tracks - stats.analysed;
  const items: { tone: "bad" | "warn" | "info"; title: string; text: string; action?: string; run?: () => void }[] = [];
  if (todo > 0 && !analysing) items.push({ tone: "info", title: `${todo} new ${todo === 1 ? "track" : "tracks"} not analysed`, text: "BPM, key, energy and mix points appear once they are analysed.", action: "Analyse now", run: onAnalyse });
  if (lossy > 0 || maybe > 0) items.push({
    tone: lossy ? "bad" : "warn", title: lossy ? `${lossy} ${lossy === 1 ? "file was" : "files were"} made from a lossy source` : `${maybe} files to double-check`,
    text: [lossy ? "They look lossless but were converted from MP3/AAC." : "", maybe ? `${maybe} more ${maybe === 1 ? "is" : "are"} possibly lossy, upsampled or padded.` : ""].join(" ").trim(),
    action: "See which", run: () => go("dash-lossless"),
  });
  if (dups) items.push({ tone: "warn", title: `${dups} groups of duplicate files`, text: "Pick which copies to keep. Extras go to the macOS Trash and can be restored.", action: "Review duplicates", run: onDuplicates });
  if (stats.errors > 0) items.push({ tone: "bad", title: `${stats.errors} unreadable ${stats.errors === 1 ? "file" : "files"}`, text: "These couldn't be opened, so they're left out of everything else.", action: "Show", run: () => go("dash-unreadable") });
  return (
    <section className="attention">
      <h2 className="att-title">{items.length ? "Needs your attention" : "All good"}</h2>
      {items.length === 0 ? (
        <p className="dim">Every track is analysed, readable and has no lossy traces or duplicates.</p>
      ) : (
        <div className="att-list">
          {items.map((it) => (
            <div key={it.title} className={"att " + it.tone}>
              <div className="att-text"><b>{it.title}</b><span>{it.text}</span></div>
              {it.action && it.run && <button className="btn small" onClick={it.run}>{it.action}</button>}
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

function Figure({ n, label, note, warn, onClick }: { n: string; label: string; note?: string; warn?: boolean; onClick?: () => void }) {
  return (
    <div className={"figure" + (onClick ? " link" : "") + (warn ? " warn" : "")} onClick={onClick}>
      <div className="figure-n">{n}</div>
      <div className="figure-l">{label}{note && <span className="faint"> · {note}</span>}</div>
    </div>
  );
}

function Meter({ label, n, of, note }: { label: string; n: number; of: number; note?: string }) {
  const pct = of ? (100 * n) / of : 0;
  return (
    <div className="meter">
      <div className="meter-l">{label}{note && <span className="faint"> · {note}</span>}</div>
      <div className="bar"><div style={{ width: `${pct}%` }} /></div>
      <div className="meter-n mono">{Math.round(pct)}%</div>
    </div>
  );
}

function Row({ k, v }: { k: string; v: number }) {
  return <div className="kvrow mono small"><span>{k}</span><span className="dim">{v}</span></div>;
}
