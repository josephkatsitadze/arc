import { useEffect, useState } from "react";
import { api, QualityInfo, Verdict } from "../api";

export const VERDICT: Record<Verdict, { short: string; label: string; cls: string }> = {
  genuine: { short: "✓", label: "No lossy traces", cls: "q-ok" },
  lossy_source: { short: "LOSSY", label: "Made from a lossy file", cls: "q-bad" },
  suspect: { short: "?", label: "Possibly from a lossy file", cls: "q-warn" },
  upsampled: { short: "UP", label: "Upsampled", cls: "q-warn" },
  padded: { short: "16b", label: "Padded bit depth (16-bit audio in a 24-bit file)", cls: "q-warn" },
  inconclusive: { short: "–", label: "Can't judge (little high-frequency content)", cls: "q-na" },
  lossy: { short: "lossy", label: "Lossy format", cls: "q-na" },
};

export function QualityBadge({ v, conf }: { v?: Verdict | null; conf?: string | null }) {
  if (!v) return <span className="qbadge q-none" title="Not checked yet (runs with analysis)">·</span>;
  const d = VERDICT[v];
  return <span className={"qbadge " + d.cls} title={`${d.label}${conf ? ` · ${conf} confidence` : ""}`}>{d.short}</span>;
}

/** The lossless check for one track, with the measurements behind it. */
export function QualityDetail({ trackId, compact = false }: { trackId: number; compact?: boolean }) {
  const [q, setQ] = useState<QualityInfo | null | undefined>(undefined);
  useEffect(() => { setQ(undefined); api.trackQuality(trackId).then((r) => setQ(r.quality)).catch(() => setQ(null)); }, [trackId]);
  if (q === undefined) return <span className="faint">…</span>;
  if (q === null) return <span className="faint">not checked yet: runs with analysis (Dashboard)</span>;
  const d = VERDICT[q.verdict];
  return (
    <span className="qdetail">
      <span><QualityBadge v={q.verdict} conf={q.confidence} /> <span className="strong">{d.label}</span> <span className="faint">· {q.confidence} confidence</span></span>
      {!compact && <span className="dim small">{q.note}</span>}
      <span className="faint small mono">
        {q.cutoff_hz ? `steepest drop ${(q.cutoff_hz / 1000).toFixed(1)} kHz (${q.cliff_db?.toFixed(0)} dB)` : ""}
        {q.content_top_hz ? ` · content to ${(q.content_top_hz / 1000).toFixed(1)} kHz` : ""}
        {q.bits_used ? ` · ${q.bits_used} bits used` : ""}
      </span>
    </span>
  );
}
