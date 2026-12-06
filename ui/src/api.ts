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
  bpm: number | null;
  key: string | null;
  energy: number | null;
  drive: number | null;
  bpm_confidence: number | null;
  key_confidence: number | null;
  key_alt: string | null;
  lufs: number | null;
  analysed: number;
  analysis_override_count: number;
  quality?: Verdict | null;
  quality_confidence?: string | null;
}

export interface AnalysisStatus {
  busy: boolean;
  state: string;
  total: number;
  done: number;
  errors: number;
  workers: number;
  current: string;
  avg_seconds: number | null;
  elapsed_s?: number;
  eta_s?: number;
  message: string;
}

export interface Segment { idx: number; start: number; end: number; start_bar: number; bars: number; label: string; energy: number; drive: number; kick: number }
export interface Cue { kind: "mix_in" | "mix_out"; time: number; bar: number; note: string }
export interface Labelled { label: string; basis: string }

export type Verdict = "genuine" | "lossy_source" | "suspect" | "upsampled" | "padded" | "inconclusive" | "lossy";
export interface QualityInfo {
  track_id: number; verdict: Verdict; confidence: "high" | "medium" | "low"; flags: string[]; note: string; label: string;
  cutoff_hz: number | null; cliff_db: number | null; above_db: number | null; hf_db: number | null; content_top_hz: number | null;
  sample_rate: number | null; bits_used: number | null; analyzed_at: string; quality_version: string;
}
export interface QualityFlagged {
  id: number; title: string | null; artist: string | null; rel_path: string; format: string; sample_rate: number | null; bit_depth: number | null;
  bitrate: number | null; verdict: Verdict; confidence: string; note: string; cutoff_hz: number | null; cliff_db: number | null;
  content_top_hz: number | null; bits_used: number | null;
}
export interface QualitySummary { counts: Partial<Record<Verdict, number>>; checked: number; total: number; flagged: QualityFlagged[]; labels: Record<Verdict, string> }
export interface DupTrack {
  id: number; path: string; rel_path: string; title: string | null; artist: string | null; format: string | null; sample_rate: number | null;
  bit_depth: number | null; bitrate: number | null; file_size: number | null; duration: number | null; bpm: number | null; key: string | null;
  quality: Verdict | null; quality_confidence: string | null; quality_note: string | null; rating: number | null;
  in_sets: number; in_crates: number; hot_cues: number; tags: number; rb_play_count: number | null; in_rekordbox: number;
}
export interface DupReviewGroup { key: number; kind: string; basis: string; similarity: number | null; certain: boolean; keep: number; why: string; tracks: DupTrack[]; reclaim: number }
export interface DupReview { groups: DupReviewGroup[]; count: number; reclaimable: number; labels: Record<Verdict, string> }
export interface RemovePlanItem { id: number; path: string; rel_path: string; title: string | null; artist: string | null; size: number | null; format: string | null; quality: Verdict | null; keep: { id: number; rel_path: string; format: string | null }; warnings: string[] }
export interface RemovePlan { items: RemovePlanItem[]; files: number; bytes: number; in_rekordbox: number }
export interface TrashEntry { id: number; track_id: number | null; path: string; kept_id: number | null; size: number | null; trashed_at: string; trash_path: string | null; restored_at: string | null; in_trash: boolean; back: boolean; can_restore: boolean }
export interface RemoveResult { moved: number; bytes: number; failed: { id: number; path: string; error: string }[]; backup: string | null; items: RemovePlanItem[] }

export interface HotCue {
  num: number; pad: string; start: number; name: string | null; color: string | null; grid: string | null; updated_at: string;
  auto: number;            // 1 = placed automatically and not edited since
  note: string | null;     // why an automatic cue was placed there
}
export interface RbCue { kind: string; num: number | null; start: number; end: number | null; name: string | null; color: string | null }
export interface CueState {
  track_id: number; hot: HotCue[]; rekordbox: RbCue[]; in_rekordbox: boolean;
  grid: { source: "rekordbox" | "ours" | "none"; bpm: number | null; beats: number[]; down: number[] };
  palette: Record<string, string>; pads: string;
  copied?: number;
  placed?: number; skipped?: number; warnings?: string[]; method?: string;   // after automatic placement
}
export interface AutoBulk { tracks: number; cues: number; skipped_with_own_cues: number; not_analysed: number }
export type Snap = "beat" | "bar" | "off";

export interface TrackDNA {
  analysis: {
    bpm: number; bpm_raw: number; bpm_confidence: number; bpm_half: number; bpm_double: number;
    grid_jitter_ms: number; grid_shift_ms: number | null; grid_coverage: number; tempo_stable: number; tempo_drift: number | null;
    first_beat: number; downbeat_confidence: number;
    key: string | null; key_name: string | null; key_strength: number; key_confidence: number;
    key_alt: string | null; key_alt_name: string | null; key_agreement: string | null;
    lufs: number; lra: number; peak_db: number; duration: number; n_bars: number;
    analyzed_at: string; analysis_version: string; seconds: number;
  };
  dna?: {
    energy: number; energy_avg: number; energy_peak: number; energy_intro: number; energy_outro: number; energy_range: number;
    drive: number; model_version: string;
    groove: { labels: Labelled[]; swing: number | null; swing_spread: number | null; kick_coverage: number; pulse_clarity: number; bass_fill: number; onset_rate: number; offbeat: number; syncopation: number; percentiles: Record<string, number | null> };
    texture: { labels: Labelled[]; brightness: number | null; low_weight: number | null; dynamics: number | null; lufs: number; lra: number };
    components: { drive: Record<string, number>; drive_weights: Record<string, number>; energy_weights: Record<string, number> };
    confidence: { energy: string; drive: string; structure: string; downbeat: number; calibration_tracks: number; note: string };
    mood: Record<string, MoodAxis> | null; vocal: VocalInfo | null; style: StyleInfo | null;
  };
  segments: Segment[];
  cues: Cue[];
  overrides: Record<string, string>;
  curves?: { bar_t: number[]; kick: number[]; loud: number[]; energy?: number[]; drive?: number[] };
  waveform?: { fps: number; n: number; low: string; mid: string; high: string };
  grid?: { first: number; period: number };
  user?: TrackUser;
  ml?: MlInfo;
}

export interface MoodInput { input: string; inverted: boolean; weight: number; value: number; percentile: number }
export interface MoodAxis { value: number; confidence: number; inputs: MoodInput[] }
export interface VocalInfo { class: string | null; confidence: number; fraction: number | null; longest_s: number | null; female: number | null; basis: string }
export interface StyleInfo {
  primary: string; primary_parent: string; primary_p: number; confidence: number; basis: string;
  secondary: { style: string; parent: string; p: number }[];
  candidates: { style: string; parent: string; p: number }[];
}
export interface MlInfo {
  ml_version: string; seconds: number; voice_fraction: number; voice_longest_s: number; voice_female: number | null;
  aggressive: number; sad: number; happy: number; relaxed: number; party: number; dark_timbre: number; dark_nsynth: number;
  danceability: number; approachability: number; engagement: number; valence: number; arousal: number;
  moodtheme_top: [string, number][]; styles: [string, number][];
  voice_curve: { hop_s: number; values: number[] } | null;
}
export interface Tag { id: number; name: string; color: string; count?: number }
export interface Crate { id: number; name: string; kind: "manual" | "smart"; query: ExplorerQuery | null; count: number }
export interface TrackUser { rating: number | null; opened_count: number; tags: Tag[]; crates: { id: number; name: string }[] }

export type Range = [number | null, number | null];
export interface ExplorerQuery {
  text?: string; bpm?: Range; bpm_halfdouble?: boolean; keys?: string[]; key_compatible?: string;
  energy?: Range; drive?: Range; duration?: Range; moods?: Record<string, Range>;
  genres?: string[]; styles?: string[]; groove?: string[]; texture?: string[]; vocal?: string[];
  tags_all?: number[]; tags_any?: number[]; tags_none?: number[]; crate?: number; rating_min?: number;
  analysed_only?: boolean; similar_to?: number; weights?: Record<string, number>;
  sort?: string; desc?: boolean; limit?: number;
}
export interface ExplorerTrack {
  id: number; title: string | null; artist: string | null; album: string | null; genre: string | null; label: string | null;
  duration: number | null; date_added: string; artwork_id: number | null; bpm: number | null; key: string | null;
  energy: number | null; drive: number | null; bpm_confidence: number | null; key_confidence: number | null; analysed: number;
  groove_labels: string[]; texture_labels: string[]; moods: Record<string, number>; vocal_class: string | null;
  vocal_fraction: number | null; style_primary: string | null; styles: string[]; tags: number[]; crates: number[];
  rating: number | null; opened_count: number; has_ml: boolean;
  similarity?: number; aspects?: Record<string, number | null>; why?: string[];
}
export interface ExplorerResult {
  total: number; tracks: ExplorerTrack[]; with_models: number; library: number;
  similarity?: { seed: number; weights: Record<string, number>; missing_aspects: string[]; aspect_labels: Record<string, string> };
}
export interface Facet { value: string; count: number }
export interface Facets {
  groove: Facet[]; texture: Facet[]; vocal: Facet[]; styles: Facet[]; genres: Facet[]; keys: Facet[];
  axes: { id: string; label: string }[]; aspects: { id: string; label: string; default: number }[];
  bpm_range: [number, number] | null; duration_range: [number, number] | null;
  library: number; with_models: number; with_mood: number;
}
export interface BriefTrack {
  id: number; title: string | null; artist: string | null; bpm: number | null; key: string | null; energy: number | null;
  drive: number | null; artwork_id: number | null; style_primary: string | null; vocal_class: string | null;
  date_added: string; duration: number | null; because?: string; score?: number; path?: string;
}
export interface Overlooked { touched: number; loved: number; note: string; groups: { id: string; title: string; basis: string; tracks: BriefTrack[] }[] }
export interface NearDupGroup { kind: "versions" | "same audio"; basis: string; similarity?: number; verdict?: string; tracks: BriefTrack[] }

export interface Validation {
  tracks_analysed: number;
  bpm: { compared: number; categories: Record<string, number>; disagreements: { id: number; file: string; tag: number; analysed: number; confidence: number; category: string }[] };
  key: { compared: number; categories: Record<string, number>; disagreements: { id: number; file: string; tag: string; analysed: string; alt: string | null; confidence: number; relation: string }[] };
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
  analysis_errors: number;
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

export interface UpdateRelease {
  version: string;
  name: string;
  url: string;
  published_at: string | null;
  notes: string;
  dmg: { name: string; size: number } | null;
}

/** The update notice: the engine asks GitHub at most once a day (when enabled). */
export interface UpdateStatus {
  current: string;
  enabled: boolean;
  checked_at: number | null;
  error: string | null;
  latest: UpdateRelease | null;
  update_available: boolean;
  show: boolean;
  releases_url: string;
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


// ---- Set Architect (Phase 5) ----
export type Pt = [number, number];
export interface Stage { kind: string; label: string; length: number; level: number }
export interface Span extends Stage { t0: number; t1: number; goal: string }
export interface Brief {
  duration_min: number; target_tracks: number; styles: string[]; styles_strict: boolean;
  bpm_range: [number, number]; bpm_start: number; bpm_end: number;
  energy_start: number; peak_intensity: number; energy_end: number;
  drive_profile: string; direction: string; atmosphere: string[]; avoid: string[]; vocals: string;
  structure: string; n_peaks: number; breakdowns: string; narrative: string; stages: Stage[];
}
export type CurveName = "energy" | "drive" | "intensity" | "bpm";
export interface SetTrack {
  id: number; title: string | null; artist: string | null; bpm: number | null; key: string | null; energy: number | null;
  drive: number | null; intensity: number | null; moods: Record<string, number>; vocal_class: string | null;
  style_primary: string | null; duration: number | null; artwork_id: number | null; groove_labels: string[]; texture_labels: string[];
}
export interface SlotTarget {
  t: number; energy: number | null; drive: number | null; intensity: number | null; bpm: number | null; minute: number;
  stage: { kind: string; label: string; goal: string }; moods: Record<string, number>;
}
export interface Slot {
  idx: number; track_id: number | null; locked: number; note: string | null; target: SlotTarget; track: SetTrack | null;
  step: { bpm_pct: number | null; half_double: boolean; key: string | null; energy: number | null } | null; missing: boolean;
}
export interface Finding { severity: "warn" | "info" | "good"; title: string; detail: string; slots: number[] }
export interface StageVerdict { kind: string; label: string; t0: number; t1: number; tracks: number; verdict: string; detail: string; slots?: number[] }
export interface SetAnalysis { findings: Finding[]; peaks: number[]; valleys: number[]; main_peak?: number; stages: StageVerdict[] }
export interface DJSet {
  id: number; name: string; preset: string | null; brief: Brief; curves: Record<CurveName, Pt[]>; generated: Record<CurveName, Pt[]>;
  custom: CurveName[]; spans: Span[]; slots: Slot[]; slot_minutes: number; analysis: SetAnalysis; updated_at: string;
}
export interface SetSummary { id: number; name: string; preset: string | null; updated_at: string; filled: number; slots: number; duration_min: number }
export interface Candidate {
  track: SetTrack; score: number; criteria: Record<string, number>; reasons: string[]; problems: string[]; summary: string;
  direction: string | null; unjudged: string[];
}
export interface Recommendation {
  target: SlotTarget; candidates: Candidate[]; directions: Candidate[]; pool: number; message?: string;
  neighbours?: { previous: SetTrack | null; next: SetTrack | null }; weights?: Record<string, number>; criteria?: Record<string, string>;
}
export interface SetOptions {
  presets: { id: string; label: string; brief: Brief }[]; stage_kinds: Record<string, { label: string; goal: string }>;
  structures: Record<string, string>; drive_profiles: Record<string, string>; directions: Record<string, string>;
  vocals: Record<string, string>; breakdowns: string[]; axes: Record<string, string>;
}

// ---- Phase 6: Transition Lab ----
export interface TPlan { out_bar: number; in_bar: number; bars: number }
export interface TTrack { id: number; title: string | null; artist: string | null; bpm: number | null; key: string | null; energy: number | null;
  drive: number | null; vocal_class: string | null; artwork_id: number | null; duration: number | null; style_primary: string | null }
export interface TFlag { id: string; label: string; detail: string; accepted: boolean }
export interface TDeck { n_bars: number; bar_s: number; bpm_grid: number; first_main: number; kick_first: number | null; kick_last: number | null;
  bounds: number[]; bar_t0: number; tempo_stable: boolean; downbeat_confidence: number | null; lufs: number | null }
export interface PreviewSettings { approach: string; gain_b_db: number; swap: number | null; master: "a" | "b"; stretch: "keylock" | "vinyl";
  pre_bars: number; post_bars: number; match_loudness: boolean; phase_correct: boolean; nudge_ms: number }
export interface Transition {
  a: TTrack; b: TTrack; plan: TPlan; suggested: TPlan; custom_plan: boolean; score: number; summary: string;
  criteria: Record<string, number>; excluded: string[]; reasons: Record<string, string>; problems: Record<string, string>;
  flags: TFlag[]; similarity: number | null;
  overlap: { bass_a: number; bass_b: number; density_a: number; density_b: number; voice_a: number | null; voice_b: number | null;
    sections_a: string[]; sections_b: string[]; a_beat_bars: number; b_intro_bars: number };
  decks: { a: TDeck; b: TDeck }; user: { rating: number | null; note: string | null; settings: PreviewSettings | null };
  weights: Record<string, number>; labels: Record<string, string>;
}
export interface SetTransitionPair { from_slot: number; to_slot: number; adjacent: boolean; a: TTrack; b: TTrack; score?: number; summary?: string;
  flags?: TFlag[]; plan?: TPlan; custom_plan?: boolean; error?: string; user?: Transition["user"] }
export interface SetTransitions { pairs: SetTransitionPair[]; mean: number | null; weakest: [number, number][] }
export type MixDirection = "any" | "lift" | "hold" | "cool";
export interface MixSuggestion {
  b: TTrack; score: number; summary: string; plan: TPlan; custom_plan: boolean;
  cues: { a_out: number; b_in: number; a_out_bar: number; b_in_bar: number; bars: number };
  tempo_change: number; tempo_note: string; energy_change: number; harmony: string | null;
  flags: TFlag[]; rating: number | null; note: string | null;
}
export interface MixNext {
  a: TTrack; direction: MixDirection; max_tempo_change: number; considered: number;
  skipped: { tempo: number; energy: number; key: number; rated_low: number; not_analysed: number; same_song: number }; suggestions: MixSuggestion[];
}
export interface MixCuesResult { placed: { track_id: number; pad: string; start: number; name: string | null; existing: boolean }[] }
export type Pts = [number, number][];
export interface PreviewRender {
  url: string; approach: string; approach_note: string; duration: number; bar_s: number; pre_bars: number; post_bars: number; bars: number;
  overlap: [number, number]; swap: number; swap_bar: number; master: "a" | "b"; stretch: string; speed: { a: number; b: number };
  tempo_change_pct: number; half_double: boolean; pitch_semitones: number; gain_b_db: number; loudness_match_db: number;
  decks: { a: { start: number; out_bar: number; bar_s: number }; b: { start: number; in_bar: number; bar_s: number; at: number } };
  automation: { a: Record<"low" | "mid" | "high", Pts>; b: Record<"low" | "mid" | "high", Pts> }; plan: TPlan;
  nudge_ms: number; phase_correct: boolean; phase: { shift_ms: number; note: string | null }; b_shift_ms: number; peak_scale_db: number; cached: boolean;
}

export const api = {
  setOptions: () => req<SetOptions>("/set-options"),
  sets: () => req<SetSummary[]>("/sets"),
  createSet: (name: string, preset?: string) => req<DJSet>("/sets", { method: "POST", body: JSON.stringify({ name, preset }) }),
  getSet: (id: number) => req<DJSet>(`/sets/${id}`),
  updateSet: (id: number, body: { name?: string; brief?: Brief; curves?: Partial<Record<CurveName, Pt[]>>; reset_curves?: CurveName[] }) =>
    req<DJSet>(`/sets/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteSet: (id: number) => req<{ ok: boolean }>(`/sets/${id}`, { method: "DELETE" }),
  setSlots: (id: number, track_ids: (number | null)[]) => req<DJSet>(`/sets/${id}/slots`, { method: "PUT", body: JSON.stringify({ track_ids }) }),
  recommend: (id: number, slot: number, limit = 12) => req<Recommendation>(`/sets/${id}/recommend?slot=${slot}&limit=${limit}`),
  // Phase 6
  transition: (a: number, b: number, plan?: Partial<TPlan>) => {
    const q = new URLSearchParams({ a: String(a), b: String(b) });
    if (plan) for (const [k, v] of Object.entries(plan)) if (v != null) q.set(k, String(v));
    return req<Transition>("/transitions/pair?" + q.toString());
  },
  saveTransition: (body: { a: number; b: number; plan?: Partial<TPlan>; reset_plan?: boolean; accepted?: string[]; rating?: number | null; clear_rating?: boolean; note?: string }) =>
    req<Transition>("/transitions/pair", { method: "PUT", body: JSON.stringify(body) }),
  nextTracks: (a: number, o: { direction?: MixDirection; max_tempo_change?: number; compatible_keys?: boolean; limit?: number } = {}) => {
    const q = new URLSearchParams({ a: String(a) });
    for (const [k, v] of Object.entries(o)) if (v != null) q.set(k, String(v));
    return req<MixNext>("/transitions/next?" + q.toString());
  },
  saveMixCues: (a: number, b: number) => req<MixCuesResult>(`/transitions/mix-cues?a=${a}&b=${b}`, { method: "POST" }),
  setTransitions: (id: number) => req<SetTransitions>(`/sets/${id}/transitions`),
  previewStatus: () => req<{ available: boolean; reason: string | null; approaches: Record<string, string> }>("/transitions/preview-status"),
  renderPreview: (body: { a: number; b: number; plan: TPlan } & Partial<PreviewSettings>) =>
    req<PreviewRender>("/transitions/preview", { method: "POST", body: JSON.stringify(body) }),
  update: () => req<UpdateStatus>("/update"),
  updateCheckNow: () => req<UpdateStatus>("/update/check", { method: "POST" }),
  updateSettings: (enabled: boolean) => req<UpdateStatus>("/update/settings", { method: "PUT", body: JSON.stringify({ enabled }) }),
  updateDismiss: (version: string) => req<UpdateStatus>("/update/dismiss", { method: "POST", body: JSON.stringify({ version }) }),
  updateOpen: () => req<{ ok: boolean; url: string }>("/update/open", { method: "POST" }),
  health: () => req<{ ok: boolean; version: string; db: string; recovery: Recovery | null }>("/health"),
  backups: () => req<{ backups: BackupFile[]; dir: string; keep: number; check: string; recovery: Recovery | null }>("/backups"),
  restoreBackup: (name: string) => req<{ restored: string; safety_backup: string | null }>("/backups/restore", { method: "POST", body: JSON.stringify({ name }) }),
  rekordbox: () => req<RbSummary>("/rekordbox"),
  rekordboxImport: (source: "master.db" | "xml", path?: string) => req<RbSummary>("/rekordbox/import", { method: "POST", body: JSON.stringify({ source, path: path ?? null }) }),
  rekordboxPlaylists: () => req<{ playlists: RbPlaylist[] }>("/rekordbox/playlists"),
  rekordboxPlaylist: (id: string) => req<{ tracks: RbPlaylistTrack[] }>("/rekordbox/playlists/" + encodeURIComponent(id)),
  rekordboxToCrate: (id: string, name?: string) => req<{ crate: Crate; tracks: number }>(`/rekordbox/playlists/${encodeURIComponent(id)}/crate`, { method: "POST", body: JSON.stringify({ name: name ?? null }) }),
  rekordboxPickXmlViaEngine: () => req<{ path: string | null }>("/rekordbox/pick-xml", { method: "POST" }),
  exportSources: () => req<{ sources: ExportSource[]; dir: string }>("/export/sources"),
  exportHistory: () => req<{ exports: ExportRecord[] }>("/export/history"),
  exportM3u8: (source: string, path?: string | null) => req<ExportResult>("/export/m3u8", { method: "POST", body: JSON.stringify({ source, path: path ?? null }) }),
  exportXml: (body: { sources: string[]; path?: string | null; bpm_key: boolean; cues: boolean; grid: boolean; hot_cues: boolean; auto_cues?: boolean }) =>
    req<ExportResult>("/export/xml", { method: "POST", body: JSON.stringify(body) }),
  pickSaveViaEngine: (name: string, ext: string) => req<{ path: string | null }>("/export/pick-save", { method: "POST", body: JSON.stringify({ name, ext }) }),
  revealExport: (path: string) => req("/export/reveal", { method: "POST", body: JSON.stringify({ path }) }),
  usbVolumes: () => req<{ volumes: UsbVolume[] }>("/usb/volumes"),
  usbCheck: (source: string, volume?: string | null) => req<UsbCheck>(`/usb/check?source=${encodeURIComponent(source)}` + (volume ? `&volume=${encodeURIComponent(volume)}` : "")),
  usbCopy: (source: string, volume: string) => req<UsbJob>("/usb/copy", { method: "POST", body: JSON.stringify({ source, volume }) }),
  usbStatus: () => req<UsbJob>("/usb/status"),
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
  analyse: (track_ids?: number[], force = false) => req<AnalysisStatus>("/analysis", { method: "POST", body: JSON.stringify({ track_ids: track_ids ?? null, force }) }),
  cancelAnalysis: () => req<AnalysisStatus>("/analysis/cancel", { method: "POST" }),
  analysisStatus: () => req<AnalysisStatus>("/analysis/status"),
  validation: () => req<Validation>("/analysis/validation"),
  trackDna: (id: number) => req<TrackDNA>(`/tracks/${id}/dna`),
  quality: () => req<QualitySummary>("/quality"),
  trackQuality: (id: number) => req<{ quality: QualityInfo | null }>(`/tracks/${id}/quality`),
  dupReview: () => req<DupReview>("/duplicates/review"),
  dupPlan: (remove: number[]) => req<RemovePlan>("/duplicates/plan", { method: "POST", body: JSON.stringify({ remove }) }),
  dupTrash: (remove: number[]) => req<RemoveResult>("/duplicates/trash", { method: "POST", body: JSON.stringify({ remove }) }),
  trashLog: () => req<TrashEntry[]>("/duplicates/trash-log"),
  restoreTrash: (ids: number[]) => req<{ restored: number; failed: { id: number; error: string }[] }>("/duplicates/restore", { method: "POST", body: JSON.stringify({ ids }) }),
  cues: (id: number) => req<CueState>(`/tracks/${id}/cues`),
  setCue: (id: number, num: number, body: { start: number; name?: string | null; color?: string | null; snap: Snap }) =>
    req<CueState>(`/tracks/${id}/cues/${num}`, { method: "PUT", body: JSON.stringify(body) }),
  deleteCue: (id: number, num: number) => req<CueState>(`/tracks/${id}/cues/${num}`, { method: "DELETE" }),
  autoCues: (id: number, mode: "fill" | "redo" = "fill") => req<CueState>(`/tracks/${id}/cues/auto?mode=${mode}`, { method: "POST" }),
  cuesFromRekordbox: (id: number, replace = false) => req<CueState>(`/tracks/${id}/cues/from-rekordbox?replace=${replace}`, { method: "POST" }),
  setAnalysisOverride: (id: number, field: string, value: string | null) =>
    req<TrackDNA>(`/tracks/${id}/analysis-override`, { method: "PUT", body: JSON.stringify({ field, value }) }),
  backup: () => req<{ path: string | null }>("/backup", { method: "POST" }),
  // Phase 4
  explore: (query: ExplorerQuery) => req<ExplorerResult>("/explorer/query", { method: "POST", body: JSON.stringify({ query }) }),
  facets: () => req<Facets>("/explorer/facets"),
  overlooked: () => req<Overlooked>("/explorer/overlooked"),
  nearDuplicates: () => req<{ count: number; groups: NearDupGroup[] }>("/explorer/near-duplicates"),
  models: () => req<{ available: boolean; missing: string[]; dir: string; source: string; licence: string }>("/models"),
  tags: () => req<Tag[]>("/tags"),
  createTag: (name: string, color?: string) => req<Tag>("/tags", { method: "POST", body: JSON.stringify({ name, color }) }),
  updateTag: (id: number, p: { name?: string; color?: string }) => req<Tag[]>("/tags/" + id, { method: "PATCH", body: JSON.stringify(p) }),
  deleteTag: (id: number) => req("/tags/" + id, { method: "DELETE" }),
  tagTracks: (id: number, track_ids: number[], remove = false) =>
    req<{ changed: number }>(`/tags/${id}/tracks`, { method: "POST", body: JSON.stringify({ track_ids, remove }) }),
  crates: () => req<Crate[]>("/crates"),
  createCrate: (name: string, kind: "manual" | "smart", query?: ExplorerQuery) =>
    req<Crate>("/crates", { method: "POST", body: JSON.stringify({ name, kind, query: query ?? null }) }),
  updateCrate: (id: number, p: { name?: string; query?: ExplorerQuery }) => req<Crate[]>("/crates/" + id, { method: "PATCH", body: JSON.stringify(p) }),
  deleteCrate: (id: number) => req("/crates/" + id, { method: "DELETE" }),
  crateTracks: (id: number, track_ids: number[], remove = false) =>
    req<{ changed: number }>(`/crates/${id}/tracks`, { method: "POST", body: JSON.stringify({ track_ids, remove }) }),
  setRating: (id: number, rating: number | null) => req<TrackUser>(`/tracks/${id}/rating`, { method: "PUT", body: JSON.stringify({ rating }) }),
  opened: (id: number) => req(`/tracks/${id}/opened`, { method: "POST" }),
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

// ---- Phase 8: Rekordbox import, export, USB, backups ----
export interface Recovery { at: string; problem: string; damaged_copy: string; restored_from: string | null; restored_backup_created: string | null }
export interface BackupFile { name: string; size: number; created: string | null; reason: string }
export interface RbSummary {
  imported: boolean; default_master: string; master_exists: boolean;
  last?: { source: string; source_path: string; snapshot_path: string | null; imported_at: string; tracks: number; matched: number; playlists: number; cues: number; grids: number; notes: string[] };
  compare?: { bpm: { n: number; equal: number; half_double: number }; key: { n: number; equal: number };
    grid: { n: number; median_ms: number; p10_ms: number; p90_ms: number; within_10ms: number; within_20ms: number; downbeats_agree: number | null } | null };
  unmatched?: { title: string; artist: string; path: string }[]; unmatched_count?: number;
}
export interface RbPlaylist { rb_id: string; parent_id: string | null; name: string; kind: "folder" | "playlist" | "smart"; seq: number; n: number; matched: number }
export interface RbPlaylistTrack { position: number; rb_id: string; track_id: number | null; title: string; artist: string; bpm: number | null; key: string | null; rating: number; path: string }
export interface ExportSource { source: string; kind: string; name: string; count: number | null }
export interface ExportRecord { id: number; kind: string; source: string; name: string; path: string; tracks: number; created_at: string; exists: boolean; backup_path: string | null }
export interface ExportResult { id: number; path: string; tracks: number; backup: string | null; missing: string[]; notes?: string[]; cues?: number; grids?: number; hot_cues?: number; auto_cues?: AutoBulk;
  rekordbox_kept?: { tracks: number; hot: number; memory: number; grids: number }; replaced_pads?: string[]; not_in_rekordbox_import?: number[];
  cue_list?: { track_id: number; title: string; t: number; name: string; bar: number; moved_ms: number }[] }
export interface UsbVolume { path: string; name: string; filesystem: string | null; filesystem_name: string; removable: boolean | null; internal?: boolean; free?: number; total?: number; status: "ok" | "check" | "problem"; fs_note: string | null; fits?: boolean }
export interface UsbCheck { source: string; name: string; total_bytes: number; volume: UsbVolume | null; counts: { ok: number; check: number; problem: number };
  profile: { name: string };
  tracks: { id: number; title: string; artist: string; format: string; sample_rate: number; bit_depth: number; size: number; level: "ok" | "check" | "problem"; issues: string[] }[] }
export interface UsbJob { busy: boolean; done?: number; total?: number; bytes?: number; dest?: string; error?: string | null; skipped?: number; playlist?: string; name?: string }

export async function pickSave(name: string, ext: ".xml" | ".m3u8", dir: string): Promise<string | null> {
  const fname = name.replace(/[\\/:*?"<>|]/g, "_") + ext;
  if (isTauri) {
    const { save } = await import("@tauri-apps/plugin-dialog");
    const r = await save({ title: "Save export as", defaultPath: dir + "/" + fname, filters: [{ name: ext === ".xml" ? "Rekordbox XML" : "M3U8 playlist", extensions: [ext.slice(1)] }] });
    return r ?? null;
  }
  return (await api.pickSaveViaEngine(name, ext)).path;
}

export async function pickXml(): Promise<string | null> {
  if (isTauri) {
    const { open } = await import("@tauri-apps/plugin-dialog");
    const r = await open({ title: "Choose the rekordbox.xml exported from Rekordbox", multiple: false, filters: [{ name: "Rekordbox XML", extensions: ["xml"] }] });
    return typeof r === "string" ? r : null;
  }
  return (await api.rekordboxPickXmlViaEngine()).path;
}
