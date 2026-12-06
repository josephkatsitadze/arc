import { Fragment, ReactNode, useEffect, useState } from "react";
import { api, UpdateStatus } from "../api";

/** "**bold**" inside a line of release notes -> <b>; everything else stays plain text. */
function inline(text: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith("**") && part.endsWith("**") ? <b key={i}>{part.slice(2, -2)}</b> : <Fragment key={i}>{part}</Fragment>);
}

function Notes({ text }: { text: string }) {
  const lines = text.split("\n").map((l) => l.trim()).filter(Boolean);
  return (
    <ul className="upd-notes">
      {lines.map((l, i) => <li key={i}>{inline(l.replace(/^[-*]\s+/, ""))}</li>)}
    </ul>
  );
}

const ago = (t: number | null) => {
  if (!t) return "never";
  const m = Math.round((Date.now() / 1000 - t) / 60);
  return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 48 * 60 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} days ago`;
};

/** Sidebar notice when a newer ARC is on GitHub, and the "About and updates" dialog behind the version line. */
export default function UpdateNotice({ open, setOpen, onStatus }: {
  open: boolean; setOpen: (v: boolean) => void; onStatus?: (s: UpdateStatus) => void;
}) {
  const [s, setRaw] = useState<UpdateStatus | null>(null);
  const setS = (v: UpdateStatus) => { setRaw(v); onStatus?.(v); };
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    // the engine decides whether a check is due (enabled, and a day since the last one)
    const run = () => api.update().then(setS).catch(() => {});
    run();
    const t = setInterval(run, 6 * 3600 * 1000);   // ARC can stay open for days
    return () => clearInterval(t);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const act = async (f: () => Promise<UpdateStatus>) => {
    setBusy(true);
    try { setS(await f()); } catch { /* engine unreachable: keep what is shown */ } finally { setBusy(false); }
  };
  const download = () => api.updateOpen().catch(() => {});
  const latest = s?.latest;

  return (
    <>
      {s?.show && latest && (
        <div className="upd-card">
          <div className="upd-title">ARC {latest.version} is available</div>
          <div className="faint small">You have {s.current}.</div>
          <div className="upd-actions">
            <button className="btn primary small" onClick={download}>Download</button>
            <button className="btn ghost small" onClick={() => setOpen(true)}>What's new</button>
            <button className="btn ghost small" onClick={() => act(() => api.updateDismiss(latest.version))} title="Hide this notice until the next version">Later</button>
          </div>
        </div>
      )}

      {open && s && (
        <div className="modal-back" onClick={() => setOpen(false)}>
          <div className="modal upd-modal" onClick={(e) => e.stopPropagation()}>
            <h2>ARC {s.current}</h2>
            {s.update_available && latest ? (
              <>
                <p><b>ARC {latest.version}</b> is available{latest.published_at ? `, released ${new Date(latest.published_at).toLocaleDateString()}` : ""}.</p>
                {latest.notes && <Notes text={latest.notes} />}
                <p className="dim small">
                  To update: download {latest.dmg ? <span className="mono">{latest.dmg.name}</span> : "the .dmg"}
                  {latest.dmg ? ` (${Math.round(latest.dmg.size / 1e6)} MB)` : ""}, open it and drag ARC onto Applications,
                  replacing this version. Your library, sets, ratings and cues are kept: they live in ARC's data folder, not in the app.
                </p>
              </>
            ) : latest ? (
              <p className="dim">You have the latest version.</p>
            ) : (
              <p className="dim">ARC hasn't checked for updates yet.</p>
            )}

            <div className="upd-settings">
              <label className="upd-toggle">
                <input type="checkbox" checked={s.enabled} disabled={busy} onChange={(e) => act(() => api.updateSettings(e.target.checked))} />
                Check for updates automatically
              </label>
              <p className="faint small">
                Once a day ARC asks GitHub for the latest release of ARC. Nothing about you, your music or your library is
                sent, and nothing is downloaded or installed without you. Everything else in ARC works offline.
              </p>
              <p className="faint small mono">
                Last checked: {ago(s.checked_at)}{s.error ? ` · ${s.error}` : ""}
              </p>
            </div>

            <div className="actions">
              <button className="btn ghost small" disabled={busy} onClick={() => act(api.updateCheckNow)}>{busy ? "Checking…" : "Check now"}</button>
              {s.update_available && <button className="btn primary small" onClick={download}>Download {latest?.version}</button>}
              <button className="btn small" onClick={() => setOpen(false)}>Close</button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
