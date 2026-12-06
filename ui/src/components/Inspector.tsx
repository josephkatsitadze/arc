import { QualityDetail } from "./Quality";
import { useEffect, useRef, useState } from "react";
import { api, artworkUrl, audioUrl, TrackDetail, TrackDNA } from "../api";
import { fmtBpm, fmtBytes, fmtDate, fmtDuration, keyName } from "../format";

const EDITABLE: { field: string; label: string; eff: keyof TrackDetail; orig: keyof TrackDetail }[] = [
  { field: "title", label: "Title", eff: "e_title", orig: "title" },
  { field: "artist", label: "Artist", eff: "e_artist", orig: "artist" },
  { field: "album", label: "Release", eff: "e_album", orig: "album" },
  { field: "genre", label: "Genre", eff: "e_genre", orig: "genre" },
  { field: "label", label: "Label", eff: "e_label", orig: "label" },
  { field: "year", label: "Year", eff: "e_year", orig: "year" },
  { field: "comment", label: "Comment", eff: "e_comment", orig: "comment" },
];

function EditableField({ t, def, onSaved }: { t: TrackDetail; def: (typeof EDITABLE)[number]; onSaved: (t: TrackDetail) => void }) {
  const value = (t[def.eff] as string | null) ?? "";
  const original = (t[def.orig] as string | null) ?? "";
  const overridden = def.field in t.overrides;
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(value);
  useEffect(() => setDraft(value), [value, t.id]);

  const saving = useRef(false);
  const save = async (v: string | null) => {
    if (saving.current) return; // Enter followed by blur must not save twice
    setEditing(false);
    if (v === value) return;
    saving.current = true;
    try {
      onSaved(await api.setOverride(t.id, def.field, v === original ? null : v));
    } finally {
      saving.current = false;
    }
  };
  return (
    <div className="kv editable">
      <div className="k">
        {def.label}
        {overridden && <span className="edited" title="Edited here. The file's own tag is unchanged.">●</span>}
      </div>
      {editing ? (
        <input
          autoFocus
          onFocus={(e) => e.target.select()}
          className="v-input"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={() => save(draft)}
          onKeyDown={(e) => {
            if (e.key === "Enter") save(draft);
            if (e.key === "Escape") {
              setDraft(value);
              setEditing(false);
            }
          }}
        />
      ) : (
        <div className="v" onClick={() => setEditing(true)} title="Click to edit">
          {value || <span className="faint">—</span>}
        </div>
      )}
      {overridden && !editing && (
        <button className="revert" title={`Revert to file tag: "${original || "empty"}"`} onClick={() => save(null)}>
          revert
        </button>
      )}
    </div>
  );
}

export default function Inspector({ trackId, onChanged, onClose, onSelect, onOpenDna }: { trackId: number | null; onChanged: () => void; onClose: () => void; onSelect: (id: number) => void; onOpenDna: (id: number) => void }) {
  const [t, setT] = useState<TrackDetail | null>(null);
  const [dna, setDna] = useState<TrackDNA | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    if (trackId == null) return setT(null);
    let alive = true;
    api.track(trackId).then((d) => alive && (setT(d), setErr(null))).catch((e) => alive && setErr(e.message));
    setDna(null);
    api.trackDna(trackId).then((d) => alive && setDna(d)).catch(() => alive && setDna(null));
    return () => {
      alive = false;
    };
  }, [trackId]);

  if (trackId == null) {
    return (
      <aside className="inspector empty">
        <p className="faint">Select a track to inspect its file, tags and analysis status.</p>
        <p className="faint small">↑ ↓ to move · ⌘F to search</p>
      </aside>
    );
  }
  if (err) return <aside className="inspector"><p className="err">{err}</p></aside>;
  if (!t) return <aside className="inspector" />;

  const art = artworkUrl(t.artwork_id);
  const saved = (d: TrackDetail) => {
    setT(d);
    onChanged();
  };

  return (
    <aside className="inspector">
      <div className="insp-head">
        <button className="close" onClick={onClose}>×</button>
        {art ? <img className="cover" src={art} alt="" /> : <div className="cover nocover">no artwork</div>}
        <div className="insp-title">{t.e_title ?? t.rel_path.split("/").pop()}</div>
        <div className="insp-artist">{t.e_artist ?? "Unknown artist"}</div>
        {!t.missing && !t.scan_error && <audio className="player" controls preload="none" src={audioUrl(t.id)} />}
      </div>

      {t.scan_error && <div className="notice err">Could not read this file: {t.scan_error}</div>}
      {t.missing ? <div className="notice warn">File not found at its last known location. It will be re-linked automatically if it reappears or was moved inside a library folder.</div> : null}

      <section>
        <h3>Analysis</h3>
        {dna ? (
          <>
            <div className="insp-dna">
              <div><div className="l">BPM</div><div className="n">{(dna.overrides.bpm ? parseFloat(dna.overrides.bpm) : dna.analysis.bpm).toFixed(1)}</div></div>
              <div><div className="l">Key</div><div className="n">{dna.overrides.key ?? dna.analysis.key}</div><div className="faint small">{keyName(dna.overrides.key ?? dna.analysis.key)}</div></div>
              <div><div className="l">Energy</div><div className="n">{dna.overrides.energy ?? dna.dna?.energy.toFixed(1)}</div></div>
              <div><div className="l">Drive</div><div className="n">{dna.overrides.drive ?? dna.dna?.drive.toFixed(1)}</div></div>
            </div>
            <div className="faint small">{dna.dna?.groove.labels.map((l) => l.label).join(" · ")}</div>
            <button className="btn small" style={{ margin: "10px 0 6px" }} onClick={() => onOpenDna(t.id)}>Open Track DNA →</button>
          </>
        ) : (
          <div className="notice muted">Not analysed yet. New tracks are analysed automatically after a scan, or start it from the Overview page.</div>
        )}
        <div className="kv">
          <div className="k">BPM <span className="src-tag">tag</span></div>
          <div className="v mono">{t.tag_bpm != null ? fmtBpm(t.tag_bpm) : <span className="faint">not tagged</span>}</div>
        </div>
        <div className="kv">
          <div className="k">Key <span className="src-tag">tag</span></div>
          <div className="v mono">{t.tag_key ?? <span className="faint">not tagged</span>}</div>
        </div>
        <p className="faint small">"tag" = written into the file by other software (Rekordbox, Beatport, Mixed In Key…), shown for comparison.</p>
      </section>

      <section>
        <h3>Metadata <span className="faint small">· edits are stored in the app, the file is never modified</span></h3>
        {EDITABLE.map((d) => <EditableField key={d.field} t={t} def={d} onSaved={saved} />)}
        {t.track_number && <div className="kv"><div className="k">Track #</div><div className="v mono">{t.track_number}</div></div>}
        {t.isrc && <div className="kv"><div className="k">ISRC</div><div className="v mono">{t.isrc}</div></div>}
      </section>

      <section>
        <h3>File</h3>
        <div className="kv"><div className="k">Format</div><div className="v mono">{t.format?.toUpperCase()} · {t.codec}</div></div>
        <div className="kv"><div className="k">Resolution</div><div className="v mono">{t.bit_depth ? `${t.bit_depth}-bit · ` : ""}{t.sample_rate ? `${(t.sample_rate / 1000).toFixed(1)} kHz` : "—"}{t.channels ? ` · ${t.channels === 2 ? "stereo" : t.channels === 1 ? "mono" : t.channels + " ch"}` : ""}</div></div>
        <div className="kv"><div className="k">Bitrate</div><div className="v mono">{t.bitrate ? `${Math.round(t.bitrate / 1000)} kbps` : "—"}</div></div>
        <div className="kv"><div className="k">Lossless</div><div className="v small"><QualityDetail trackId={t.id} compact /></div></div>
        <div className="kv"><div className="k">Duration</div><div className="v mono">{fmtDuration(t.duration)}</div></div>
        <div className="kv"><div className="k">Size</div><div className="v mono">{fmtBytes(t.file_size)}</div></div>
        <div className="kv"><div className="k">Added</div><div className="v mono">{fmtDate(t.date_added)}</div></div>
        <div className="kv"><div className="k">Audio MD5</div><div className="v mono faint" title="MD5 of the decoded audio stored in the FLAC header; identical values mean identical audio">{t.audio_md5 ? t.audio_md5.slice(0, 16) + "…" : "—"}</div></div>
        <div className="path mono" title={t.path}>{t.rel_path}</div>
        <button className="btn ghost small" onClick={() => api.reveal(t.id)} disabled={!!t.missing}>Reveal in Finder</button>
      </section>

      {t.duplicates.length > 0 && (
        <section>
          <h3>Duplicates <span className="count-badge">{t.duplicates.length}</span></h3>
          {t.duplicates.map((d) => (
            <button key={d.id} className="dup-link" onClick={() => onSelect(d.id)}>
              <span className="dup-kind">{d.kind}</span>
              <span className="mono small">{d.path.split("/").slice(-2).join("/")}</span>
            </button>
          ))}
        </section>
      )}
    </aside>
  );
}
