import { useEffect, useMemo, useRef, useState } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import { api, artworkUrl, TrackRow } from "../api";
import { fmtBpm, fmtDate, fmtDuration, fmtRate, keyName } from "../format";
import Inspector from "../components/Inspector";
import { QualityBadge } from "../components/Quality";

type SortKey = "title" | "artist" | "album" | "genre" | "label" | "bpm" | "key" | "energy" | "drive" | "duration" | "format" | "sample_rate" | "quality" | "date_added";

const COLS: { key: SortKey | null; label: string; title?: string; cls?: string }[] = [
  { key: null, label: "" },
  { key: "title", label: "Title" },
  { key: "artist", label: "Artist" },
  { key: "album", label: "Release" },
  { key: "genre", label: "Genre" },
  { key: "bpm", label: "BPM", title: "Analysed BPM. Dimmed with ? = low confidence. Grey italic = file tag, not yet analysed.", cls: "num" },
  { key: "key", label: "Key", title: "Analysed key (Camelot). Dimmed with ? = low confidence. Grey italic = file tag, not yet analysed.", cls: "num" },
  { key: "energy", label: "Energy", title: "Main-section energy, 1-10, relative to your library" },
  { key: "drive", label: "Drive", title: "Rhythmic propulsion, 1-10, relative to your library" },
  { key: "duration", label: "Time", cls: "num" },
  { key: "sample_rate", label: "Bit/kHz", cls: "num" },
  { key: "quality", label: "Lossless", title: "Lossless check: ✓ no lossy traces · LOSSY made from a lossy file · ? possibly · UP upsampled · 16b padded bit depth. Sort to see problems first." },
  { key: "date_added", label: "Added", cls: "num" },
];

function BpmCell({ r }: { r: TrackRow }) {
  if (r.bpm != null) {
    const low = (r.bpm_confidence ?? 1) < 0.5;
    const tagOff = r.tag_bpm != null && Math.abs(r.tag_bpm - r.bpm) > 0.5;
    return (
      <div className={"cell num" + (low ? " lowconf" : "")} title={tagOff ? `Tag says ${r.tag_bpm}` : undefined}>
        {tagOff && <span className="mismatch">≠</span>}
        {r.bpm.toFixed(1)}{low && "?"}
      </div>
    );
  }
  return <div className="cell num tagonly">{fmtBpm(r.tag_bpm)}</div>;
}

function KeyCell({ r }: { r: TrackRow }) {
  if (r.key) {
    const low = (r.key_confidence ?? 1) < 0.5;
    return <div className={"cell num" + (low ? " lowconf" : "")} title={`${keyName(r.key)}${r.key_alt ? ` · alt ${r.key_alt} ${keyName(r.key_alt)}` : ""}`}>{r.key}{low && "?"}</div>;
  }
  return <div className="cell num tagonly">{r.tag_key && r.tag_key.length < 8 ? r.tag_key : ""}</div>;
}

function Meter10({ v }: { v: number | null }) {
  if (v == null) return <div className="cell" />;
  return (
    <div className="cell m10" title={v.toFixed(1)}>
      <span className="m10-bar"><span style={{ width: `${((v - 1) / 9) * 100}%` }} /></span>
      <span className="mono">{v.toFixed(1)}</span>
    </div>
  );
}

export default function Library({ rev, onScan, goDashboard, onOpenDna }: { rev: number; onScan: () => void; goDashboard: () => void; onOpenDna: (id: number) => void }) {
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
                <span>{c.label}</span>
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
                    onDoubleClick={() => r.analysed && onOpenDna(r.id)}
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
                    <BpmCell r={r} />
                    <KeyCell r={r} />
                    <Meter10 v={r.energy} />
                    <Meter10 v={r.drive} />
                    <div className="cell num">{fmtDuration(r.duration)}</div>
                    <div className={"cell num" + ((r.bit_depth ?? 0) >= 24 ? " hires" : " dim")}>{fmtRate(r.sample_rate, r.bit_depth)}</div>
                    <div className="cell"><QualityBadge v={r.quality} conf={r.quality_confidence} /></div>
                    <div className="cell num faint">{fmtDate(r.date_added)}</div>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
        <div className="legend">BPM · Key · Energy · Drive are analysed by this app. <span className="lowconf">dim?</span> = low confidence · <span className="mismatch">≠</span> = file tag disagrees · <span className="tagonly">grey italic</span> = file tag, not yet analysed · double-click a track for its DNA</div>
      </div>
      <Inspector trackId={selected} onChanged={() => setLocalRev((x) => x + 1)} onClose={() => setSelected(null)} onSelect={setSelected} onOpenDna={onOpenDna} />
    </div>
  );
}
