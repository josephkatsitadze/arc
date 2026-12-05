import { useEffect, useMemo, useRef, useState } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import { api, artworkUrl, TrackRow } from "../api";
import { fmtBpm, fmtDate, fmtDuration, fmtRate } from "../format";
import Inspector from "../components/Inspector";

type SortKey = "title" | "artist" | "album" | "genre" | "label" | "tag_bpm" | "tag_key" | "duration" | "format" | "sample_rate" | "date_added";

const COLS: { key: SortKey | null; label: string; title?: string; cls?: string }[] = [
  { key: null, label: "" },
  { key: "title", label: "Title" },
  { key: "artist", label: "Artist" },
  { key: "album", label: "Release" },
  { key: "genre", label: "Genre" },
  { key: "label", label: "Label" },
  { key: "tag_bpm", label: "BPM", title: "BPM from file tags, written by other software (e.g. Rekordbox, Beatport). Not analysed by this app yet.", cls: "num" },
  { key: "tag_key", label: "Key", title: "Key from file tags, written by other software. Not analysed by this app yet.", cls: "num" },
  { key: "duration", label: "Time", cls: "num" },
  { key: "format", label: "Fmt" },
  { key: "sample_rate", label: "Bit/kHz", cls: "num" },
  { key: "date_added", label: "Added", cls: "num" },
];

export default function Library({ rev, onScan, goDashboard }: { rev: number; onScan: () => void; goDashboard: () => void }) {
  const [rows, setRows] = useState<TrackRow[]>([]);
  const [total, setTotal] = useState(0);
  const [q, setQ] = useState("");
  const [fmt, setFmt] = useState<string>("");
  const [sort, setSort] = useState<SortKey>("artist");
  const [desc, setDesc] = useState(false);
  const [selected, setSelected] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [localRev, setLocalRev] = useState(0);
  const parentRef = useRef<HTMLDivElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    let alive = true;
    const t = setTimeout(async () => {
      try {
        const r = await api.tracks({ q, sort, desc, format: fmt || undefined });
        if (!alive) return;
        setRows(r.tracks);
        setTotal(r.total);
      } finally {
        if (alive) setLoading(false);
      }
    }, q ? 120 : 0);
    return () => {
      alive = false;
      clearTimeout(t);
    };
  }, [q, sort, desc, fmt, rev, localRev]);

  // keyboard: ⌘F focuses search, ↑/↓ move selection
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "f") {
        e.preventDefault();
        searchRef.current?.focus();
        searchRef.current?.select();
        return;
      }
      const tag = (e.target as HTMLElement).tagName;
      if (tag === "INPUT" || tag === "TEXTAREA") return;
      if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
      e.preventDefault();
      const i = rows.findIndex((r) => r.id === selected);
      const next = e.key === "ArrowDown" ? Math.min(rows.length - 1, i + 1) : Math.max(0, i - 1);
      if (rows[next]) {
        setSelected(rows[next].id);
        virt.scrollToIndex(next, { align: "auto" });
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const virt = useVirtualizer({
    count: rows.length,
    getScrollElement: () => parentRef.current,
    estimateSize: () => 30,
    overscan: 20,
  });

  const formats = useMemo(() => {
    const m = new Map<string, number>();
    rows.forEach((r) => r.format && m.set(r.format, (m.get(r.format) ?? 0) + 1));
    return [...m.entries()].sort((a, b) => b[1] - a[1]);
  }, [rows]);

  const clickSort = (k: SortKey | null) => {
    if (!k) return;
    if (k === sort) setDesc(!desc);
    else {
      setSort(k);
      setDesc(k === "date_added");
    }
  };

  if (!loading && total === 0 && !q && !fmt) {
    return (
      <div className="page empty-state">
        <h1 className="page-title">Library</h1>
        <p className="lede">No tracks yet. Add a music folder on the Dashboard and scan it. Files are only read, never modified.</p>
        <button className="btn primary" onClick={goDashboard}>Go to Dashboard</button>
      </div>
    );
  }

  return (
    <div className="library">
      <div className="lib-main">
        <header className="toolbar" data-tauri-drag-region>
          <h1 className="page-title inline">Library</h1>
          <div className="search">
            <input ref={searchRef} placeholder="Search title, artist, release, genre, label, path   ⌘F" value={q} onChange={(e) => setQ(e.target.value)} />
            {q && <button className="clear" onClick={() => setQ("")}>×</button>}
          </div>
          <div className="chips">
            <button className={"chip" + (fmt === "" ? " on" : "")} onClick={() => setFmt("")}>All</button>
            {(fmt ? [[fmt, total] as [string, number]] : formats).map(([f, n]) => (
              <button key={f} className={"chip" + (fmt === f ? " on" : "")} onClick={() => setFmt(fmt === f ? "" : f)}>
                {f.toUpperCase()} <span className="dim">{n}</span>
              </button>
            ))}
          </div>
          <div className="spacer" />
          <span className="count mono">{rows.length.toLocaleString()} tracks</span>
          <button className="btn ghost" onClick={onScan} title="Rescan all folders. Unchanged files are skipped.">Rescan</button>
        </header>

        <div className="table">
          <div className="thead row">
            {COLS.map((c, i) => (
              <div key={i} className={"cell " + (c.cls ?? "") + (c.key ? " sortable" : "") + (sort === c.key ? " sorted" : "")} title={c.title} onClick={() => clickSort(c.key)}>
                <span className={c.title ? "tagged" : ""}>{c.label}</span>
                {sort === c.key && <span className="arrow">{desc ? "↓" : "↑"}</span>}
              </div>
            ))}
          </div>
          <div className="tbody" ref={parentRef}>
            <div style={{ height: virt.getTotalSize(), position: "relative" }}>
              {virt.getVirtualItems().map((v) => {
                const r = rows[v.index];
                const art = artworkUrl(r.artwork_id);
                return (
                  <div
                    key={r.id}
                    className={"row" + (r.id === selected ? " sel" : "") + (r.missing ? " missing" : "") + (r.scan_error ? " error" : "")}
                    style={{ transform: `translateY(${v.start}px)`, height: v.size }}
                    onClick={() => setSelected(r.id)}
                  >
                    <div className="cell art">{art ? <img src={art} loading="lazy" alt="" /> : <span className="noart" />}</div>
                    <div className="cell strong" title={r.title ?? r.rel_path}>
                      {r.title ?? <span className="dim">{r.rel_path.split("/").pop()}</span>}
                      {r.override_count > 0 && <span className="edited" title="Edited in DJ Intelligence (file unchanged)">●</span>}
                      {r.missing ? <span className="flag">missing</span> : null}
                      {r.scan_error ? <span className="flag err">unreadable</span> : null}
                    </div>
                    <div className="cell">{r.artist ?? <span className="faint">—</span>}</div>
                    <div className="cell dim">{r.album}</div>
                    <div className="cell dim">{r.genre}</div>
                    <div className="cell dim">{r.label}</div>
                    <div className="cell num tagval">{fmtBpm(r.tag_bpm)}</div>
                    <div className="cell num tagval">{r.tag_key}</div>
                    <div className="cell num">{fmtDuration(r.duration)}</div>
                    <div className="cell dim upper">{r.format}</div>
                    <div className={"cell num" + ((r.bit_depth ?? 0) >= 24 ? " hires" : " dim")}>{fmtRate(r.sample_rate, r.bit_depth)}</div>
                    <div className="cell num faint">{fmtDate(r.date_added)}</div>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
        <div className="legend">BPM and Key columns show values from file tags written by other software. They are unverified; this app has not analysed them yet.</div>
      </div>
      <Inspector trackId={selected} onChanged={() => setLocalRev((x) => x + 1)} onClose={() => setSelected(null)} onSelect={setSelected} />
    </div>
  );
}
