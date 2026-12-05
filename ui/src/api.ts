// Typed client for the local engine (127.0.0.1 only; nothing leaves the machine).
export const ENGINE = "http://127.0.0.1:47815";

export const isTauri = typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;

export interface Folder {
  id: number;
  path: string;
  added_at: string;
  last_scanned_at: string | null;
  enabled: number;
  track_count: number;
  online: boolean;
}

export interface TrackRow {
  id: number;
  title: string | null;
  artist: string | null;
  album: string | null;
  genre: string | null;
  label: string | null;
  year: string | null;
  duration: number | null;
  format: string | null;
  sample_rate: number | null;
  bit_depth: number | null;
  bitrate: number | null;
  tag_bpm: number | null;
  tag_key: string | null;
  artwork_id: number | null;
  date_added: string;
  missing: number;
  scan_error: string | null;
  override_count: number;
  rel_path: string;
  folder_id: number;
}

export interface TrackDetail {
  id: number;
  path: string;
  rel_path: string;
  file_size: number;
  file_mtime: number;
  quick_hash: string | null;
  audio_md5: string | null;
  format: string | null;
  codec: string | null;
  sample_rate: number | null;
  bit_depth: number | null;
  bitrate: number | null;
  channels: number | null;
  duration: number | null;
  title: string | null;
  artist: string | null;
  album: string | null;
  album_artist: string | null;
  genre: string | null;
  year: string | null;
  label: string | null;
  comment: string | null;
  track_number: string | null;
  isrc: string | null;
  tag_bpm: number | null;
  tag_key: string | null;
  artwork_id: number | null;
  date_added: string;
  date_modified: string | null;
  missing: number;
  scan_error: string | null;
  e_title: string | null;
  e_artist: string | null;
  e_album: string | null;
  e_genre: string | null;
  e_label: string | null;
  e_year: string | null;
  e_comment: string | null;
  overrides: Record<string, { value: string | null; updated_at: string }>;
  analysis: { stage: string; status: string; error: string | null }[];
  duplicates: { id: number; path: string; format: string; kind: string }[];
}

export interface ScanStatus {
  busy: boolean;
  scan_id: number | null;
  state: string;
  phase_detail: string;
  folders: string[];
  offline_folders: string[];
  total: number;
  processed: number;
  new: number;
  updated: number;
  unchanged: number;
  moved: number;
  missing: number;
  errors: number;
  current: string;
  message: string;
  elapsed_s?: number;
}

export interface Stats {
  tracks: number;
  missing: number;
  errors: number;
  total_duration_s: number;
  total_bytes: number;
  with_artwork: number;
  with_tag_bpm: number;
  with_tag_key: number;
  without_artist: number;
  analysed: number;
  formats: { format: string; n: number }[];
  resolutions: { sample_rate: number; bit_depth: number | null; n: number }[];
  genres: { genre: string; n: number }[];
}

export interface DupGroup {
  kind: "exact audio" | "identical file" | "probable";
  tracks: { id: number; path: string; title: string; artist: string; format: string; duration: number; sample_rate: number; bit_depth: number | null; file_size: number }[];
}

export interface ScanRun {
  id: number;
  started_at: string;
  finished_at: string | null;
  status: string;
  files_seen: number;
  files_new: number;
  files_updated: number;
  files_unchanged: number;
  files_missing: number;
  files_moved: number;
  errors: number;
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(ENGINE + path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  if (!r.ok) {
    let detail = r.statusText;
    try {
      detail = (await r.json()).detail ?? detail;
    } catch {
      /* not json */
    }
    throw new Error(detail);
  }
  return r.json() as Promise<T>;
}

export const api = {
  health: () => req<{ ok: boolean; version: string; db: string }>("/health"),
  folders: () => req<Folder[]>("/folders"),
  addFolder: (path: string) => req<{ id: number }>("/folders", { method: "POST", body: JSON.stringify({ path }) }),
  removeFolder: (id: number) => req("/folders/" + id, { method: "DELETE" }),
  pickFolderViaEngine: () => req<{ path: string | null }>("/folders/pick", { method: "POST" }),
  scan: (folder_ids?: number[]) => req<ScanStatus>("/scan", { method: "POST", body: JSON.stringify({ folder_ids: folder_ids ?? null }) }),
  cancelScan: () => req<ScanStatus>("/scan/cancel", { method: "POST" }),
  scanStatus: () => req<ScanStatus>("/scan/status"),
  scanHistory: () => req<ScanRun[]>("/scan/history"),
  scanErrors: () => req<{ id: number; path: string; scan_error: string }[]>("/scan/errors"),
  tracks: (p: { q?: string; sort?: string; desc?: boolean; format?: string }) => {
    const s = new URLSearchParams();
    if (p.q) s.set("q", p.q);
    if (p.sort) s.set("sort", p.sort);
    if (p.desc) s.set("desc", "true");
    if (p.format) s.set("format", p.format);
    return req<{ total: number; tracks: TrackRow[] }>("/tracks?" + s.toString());
  },
  track: (id: number) => req<TrackDetail>("/tracks/" + id),
  setOverride: (id: number, field: string, value: string | null) =>
    req<TrackDetail>(`/tracks/${id}/override`, { method: "PUT", body: JSON.stringify({ field, value }) }),
  reveal: (id: number) => req(`/tracks/${id}/reveal`, { method: "POST" }),
  stats: () => req<Stats>("/stats"),
  duplicates: () => req<{ count: number; groups: DupGroup[] }>("/duplicates"),
  backup: () => req<{ path: string | null }>("/backup", { method: "POST" }),
};

export const artworkUrl = (id: number | null) => (id ? `${ENGINE}/artwork/${id}` : null);
export const audioUrl = (id: number) => `${ENGINE}/tracks/${id}/audio`;

export async function pickFolder(): Promise<string | null> {
  if (isTauri) {
    const { open } = await import("@tauri-apps/plugin-dialog");
    const r = await open({ directory: true, multiple: false, title: "Choose a music folder" });
    return typeof r === "string" ? r : null;
  }
  return (await api.pickFolderViaEngine()).path;
}
