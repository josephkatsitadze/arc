import { useEffect, useState } from "react";
import { api, Tag } from "../api";

export function Stars({ value, onChange, size = 13 }: { value: number | null; onChange: (v: number | null) => void; size?: number }) {
  const [hover, setHover] = useState<number | null>(null);
  const shown = hover ?? value ?? 0;
  return (
    <span className="stars" onMouseLeave={() => setHover(null)} title={value ? `${value}★ — click the same star to clear` : "Rate (only stored in this app)"}>
      {[1, 2, 3, 4, 5].map((n) => (
        <button key={n} style={{ fontSize: size }} className={n <= shown ? "on" : ""} onMouseEnter={() => setHover(n)}
          onClick={(e) => { e.stopPropagation(); onChange(value === n ? null : n); }}>★</button>
      ))}
    </span>
  );
}

export function TagChip({ tag, onRemove }: { tag: Tag; onRemove?: () => void }) {
  return (
    <span className="tagchip" style={{ borderColor: tag.color, color: tag.color }}>
      {tag.name}
      {onRemove && <button onClick={(e) => { e.stopPropagation(); onRemove(); }} title="Remove tag">×</button>}
    </span>
  );
}

/** Tags on one or more tracks: shows the current ones (when one track), adds existing or new tags. */
export function TagEditor({ trackIds, current, onChanged }: { trackIds: number[]; current: Tag[]; onChanged: () => void }) {
  const [all, setAll] = useState<Tag[]>([]);
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (open) api.tags().then(setAll);
  }, [open]);
  const have = new Set(current.map((t) => t.id));
  const matches = all.filter((t) => !have.has(t.id) && t.name.toLowerCase().includes(q.toLowerCase()));
  const exact = all.some((t) => t.name.toLowerCase() === q.trim().toLowerCase());
  const add = async (t: Tag) => {
    await api.tagTracks(t.id, trackIds);
    setQ("");
    setOpen(false);
    onChanged();
  };
  const create = async () => {
    try {
      const t = await api.createTag(q.trim());
      await add(t);
      setErr(null);
    } catch (e) {
      setErr((e as Error).message);
    }
  };
  return (
    <span className="tageditor">
      {current.map((t) => (
        <TagChip key={t.id} tag={t} onRemove={async () => { await api.tagTracks(t.id, trackIds, true); onChanged(); }} />
      ))}
      {!open ? (
        <button className="tagadd" onClick={() => setOpen(true)}>+ tag{trackIds.length > 1 ? ` ${trackIds.length} tracks` : ""}</button>
      ) : (
        <span className="tagpop">
          <input autoFocus placeholder="tag name…" value={q} onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape") setOpen(false);
              if (e.key === "Enter") { if (matches[0] && (exact || !q.trim())) add(matches[0]); else if (q.trim()) create(); }
            }} onBlur={() => setTimeout(() => setOpen(false), 150)} />
          <span className="tagpop-list">
            {matches.slice(0, 8).map((t) => (
              <button key={t.id} onMouseDown={(e) => e.preventDefault()} onClick={() => add(t)}><i style={{ background: t.color }} />{t.name}<span className="faint">{t.count}</span></button>
            ))}
            {q.trim() && !exact && <button onMouseDown={(e) => e.preventDefault()} onClick={create}>create “{q.trim()}”</button>}
            {err && <span className="err small">{err}</span>}
          </span>
        </span>
      )}
    </span>
  );
}
