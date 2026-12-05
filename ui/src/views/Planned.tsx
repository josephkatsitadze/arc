const PLANS: Record<string, string[]> = {
  dna: [
    "BPM with half/double-time alternatives and tempo stability; beat grid and downbeats (Essentia).",
    "Key with confidence from two EDM-tuned profiles; low confidence shown, never hidden.",
    "EBU R128 loudness, true peak, 3-band waveform.",
    "Energy and Drive timelines per bar; structural sections and phrase-aligned mix-in/out points.",
    "Mood, groove, texture and vocal descriptors with confidence. Every value is editable.",
  ],
  explorer: ["Combined filters on every DNA axis", "Similarity search that does not rely on BPM/key alone", "Library map", "Overlooked-track discovery", "Acoustic-fingerprint near-duplicates"],
  architect: ["Set briefs and presets", "Spine canvas with energy / drive / emotion / BPM curves", "Draw your own target curves", "Per-slot recommendations with written reasons and risks", "Peak and valley checks"],
  transitions: ["Pair scoring 1–100 with explanation", "Bass, vocal, groove and phrase compatibility", "Real two-track audio preview rendered by the engine (tempo-matched, EQ / bass swap)"],
  critic: ["Technical, musical and narrative review", "Weakest transitions and missed opportunities", "Alternatives from your library", "Optional local LLM for written critique; no audio ever leaves the Mac"],
  export: ["Rekordbox XML export (documented import path; the Rekordbox database is never written)", "M3U8 playlists", "Pioneer USB preparation", "Backups before every write"],
};

export default function Planned({ id, label, phase }: { id: string; label: string; phase: number }) {
  return (
    <div className="page">
      <div className="eyebrow">Phase {phase} · not built yet</div>
      <h1 className="page-title">{label}</h1>
      <p className="lede">This module doesn't exist yet. When it's built, it will:</p>
      <ul className="plan-list">
        {(PLANS[id] ?? []).map((p) => <li key={p}>{p}</li>)}
      </ul>
      <p className="faint small">See docs/ARCHITECTURE.md for the full design.</p>
    </div>
  );
}
