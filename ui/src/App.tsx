import { useCallback, useEffect, useState } from "react";
import { AnalysisStatus, api, ScanStatus } from "./api";
import Dashboard from "./views/Dashboard";
import Explorer, { Tab as ExTab } from "./views/Explorer";
import SetArchitect from "./views/SetArchitect";
import TransitionLab, { LabRequest } from "./views/TransitionLab";
import Library from "./views/Library";
import Export from "./views/Export";
import TrackDNA from "./views/TrackDNA";
import Logo from "./components/Logo";
import UpdateNotice from "./components/UpdateNotice";

export type ViewId = "dashboard" | "library" | "dna" | "explorer" | "architect" | "transitions" | "export";

/** Sidebar, in the order you work: know your music, shape a set, take it to the booth. */
const NAV: { id: ViewId; label: string; hint: string; group: string }[] = [
  { id: "dashboard", label: "Overview", hint: "Health, lossless check, duplicates", group: "Your music" },
  { id: "library", label: "Library", hint: "Every track, sortable", group: "Your music" },
  { id: "dna", label: "Track DNA", hint: "One track in depth", group: "Your music" },
  { id: "explorer", label: "Explorer", hint: "Find, crates, duplicates", group: "Build a set" },
  { id: "architect", label: "Set Architect", hint: "Plan a set from a brief", group: "Build a set" },
  { id: "transitions", label: "Transition Lab", hint: "Hear how two tracks mix", group: "Build a set" },
  { id: "export", label: "Rekordbox & USB", hint: "Import, export, backups", group: "Take it out" },
];

export default function App() {
  const [view, setView] = useState<ViewId>("dashboard");
  const [exTab, setExTab] = useState<ExTab | null>(null);
  const clearExTab = useCallback(() => setExTab(null), []);
  const [engine, setEngine] = useState<"connecting" | "up" | "down">("connecting");
  const [version, setVersion] = useState("");
  const [aboutOpen, setAboutOpen] = useState(false);
  const [updateWaiting, setUpdateWaiting] = useState(false);
  const [scan, setScan] = useState<ScanStatus | null>(null);
  const [analysis, setAnalysis] = useState<AnalysisStatus | null>(null);
  const [libraryRev, setLibraryRev] = useState(0); // bump to make views refetch
  const [dnaTrack, setDnaTrack] = useState<number | null>(null);
  const [similarSeed, setSimilarSeed] = useState<number | null>(null);
  const [dnaFrom, setDnaFrom] = useState<ViewId>("dashboard"); // where Track DNA was opened from, for Back
  // Explorer and Set Architect stay mounted (hidden) once visited, so their state survives a trip to Track DNA
  const [opened, setOpened] = useState<Set<ViewId>>(new Set());
  useEffect(() => { if ((view === "explorer" || view === "architect" || view === "transitions") && !opened.has(view)) setOpened(new Set([...opened, view])); }, [view, opened]);
  const [labReq, setLabReq] = useState<LabRequest | null>(null);
  const openTransition = (a: number, b: number, setId?: number) => { setLabReq({ a, b, setId, key: Date.now() }); setView("transitions"); };
  const findSimilar = (id: number) => {
    setSimilarSeed(id);
    setView("explorer");
  };
  const openDna = (id: number) => {
    setDnaTrack(id);
    if (view !== "dna") setDnaFrom(view);
    setView("dna");
  };

  // engine health: retry until the sidecar is up
  useEffect(() => {
    let alive = true;
    let tries = 0;
    const ping = async () => {
      try {
        const h = await api.health();
        if (!alive) return;
        setVersion(h.version);
        setEngine("up");
      } catch {
        if (!alive) return;
        tries += 1;
        setEngine(tries > 15 ? "down" : "connecting");
        setTimeout(ping, 700);
      }
    };
    ping();
    return () => {
      alive = false;
    };
  }, []);

  // scan polling: fast while busy, slow otherwise
  const pollScan = useCallback(async () => {
    try {
      const [s, an] = await Promise.all([api.scanStatus(), api.analysisStatus()]);
      setScan((prev) => {
        if (prev?.busy && !s.busy) setLibraryRev((r) => r + 1);
        return s;
      });
      setAnalysis((prev) => {
        if (prev?.busy && (!an.busy || an.done - prev.done >= 50)) setLibraryRev((r) => r + 1);
        return an;
      });
      return s.busy || an.busy;
    } catch {
      return false;
    }
  }, []);

  useEffect(() => {
    if (engine !== "up") return;
    let t: ReturnType<typeof setTimeout>;
    let alive = true;
    const loop = async () => {
      const busy = await pollScan();
      if (alive) t = setTimeout(loop, busy ? 400 : 3000);
    };
    loop();
    return () => {
      alive = false;
      clearTimeout(t);
    };
  }, [engine, pollScan]);

  const startAnalysis = async (force = false) => {
    try {
      setAnalysis(await api.analyse(undefined, force));
    } catch (e) {
      alert((e as Error).message);
    }
  };

  const startScan = async (ids?: number[]) => {
    try {
      setScan(await api.scan(ids));
    } catch (e) {
      alert((e as Error).message);
    }
  };

  if (engine !== "up") {
    return (
      <div className="boot">
        <div className="boot-mark"><Logo height={40} /></div>
        {engine === "connecting" ? (
          <p className="dim">Starting analysis engine…</p>
        ) : (
          <>
            <p>The analysis engine is not reachable on 127.0.0.1:47815.</p>
            <p className="dim">Start it from the project folder:</p>
            <pre>cd engine && uv run python -m djint serve</pre>
          </>
        )}
      </div>
    );
  }

  return (
    <div className="shell">
      <aside className="sidebar" data-tauri-drag-region>
        <div className="brand" data-tauri-drag-region>
          <Logo height={20} />
          <button className="brand-sub brand-ver" onClick={() => setAboutOpen(true)} title="About ARC and updates">
            offline · engine {version}{updateWaiting && <span className="upd-dot" title="An update is available" />}
          </button>
        </div>
        <nav>
          {NAV.map((n, i) => (
            <div key={n.id} className="nav-entry">
              {(i === 0 || NAV[i - 1].group !== n.group) && <div className="nav-group">{n.group}</div>}
              <button className={"nav-item" + (view === n.id ? " active" : "")} onClick={() => setView(n.id)} title={n.hint}>
                <span className="nav-label">{n.label}</span>
                <span className="nav-hint">{n.hint}</span>
              </button>
            </div>
          ))}
        </nav>
        <div className="sidebar-foot">
          <UpdateNotice open={aboutOpen} setOpen={setAboutOpen} onStatus={(u) => setUpdateWaiting(u.update_available)} />
          {analysis?.busy && (
            <div className="scan-mini">
              <div className="scan-mini-label">
                <span className="pulse" /> Analysing {analysis.done}/{analysis.total || "…"}
              </div>
              <div className="bar"><div style={{ width: `${analysis.total ? (100 * analysis.done) / analysis.total : 0}%` }} /></div>
              {analysis.eta_s != null && <div className="faint small mono">~{Math.ceil(analysis.eta_s / 60)} min left</div>}
            </div>
          )}
          {scan?.busy ? (
            <div className="scan-mini">
              <div className="scan-mini-label">
                <span className="pulse" /> Scanning {scan.processed}/{scan.total || "…"}
              </div>
              <div className="bar"><div style={{ width: `${scan.total ? (100 * scan.processed) / scan.total : 0}%` }} /></div>
            </div>
          ) : (
            <div className="side-status"><span className="dot ok" /> Engine running · your files are never changed without asking</div>
          )}
        </div>
      </aside>
      <main className="main">
        {view === "dashboard" && <Dashboard scan={scan} analysis={analysis} onAnalyse={startAnalysis} rev={libraryRev} onScan={startScan} onChanged={() => setLibraryRev((r) => r + 1)} onOpenLibrary={() => setView("library")} onOpenDna={openDna} onOpenDuplicates={() => { setExTab("duplicates"); setView("explorer"); }} />}
        {view === "library" && <Library rev={libraryRev} onScan={() => startScan()} goDashboard={() => setView("dashboard")} onOpenDna={openDna} />}
        {view === "dna" && <TrackDNA trackId={dnaTrack} onPick={openDna} backLabel={NAV.find((n) => n.id === dnaFrom)?.label ?? "Library"} onBack={() => setView(dnaFrom)} onFindSimilar={findSimilar} />}
        {/* Explorer stays mounted (hidden) after the first visit so filters, results and scroll survive a trip to Track DNA */}
        {(opened.has("architect") || view === "architect") && (
          <div style={{ display: view === "architect" ? "contents" : "none" }}>
            <SetArchitect active={view === "architect"} onOpenDna={openDna} onOpenTransition={openTransition} />
          </div>
        )}
        {(opened.has("explorer") || view === "explorer") && (
          <div style={{ display: view === "explorer" ? "contents" : "none" }}>
            <Explorer active={view === "explorer"} rev={libraryRev} onOpenDna={openDna} seed={similarSeed} onSeedUsed={() => setSimilarSeed(null)}
              openTab={exTab} onTabUsed={clearExTab} onChanged={() => setLibraryRev((r) => r + 1)} />
          </div>
        )}
        {(opened.has("transitions") || view === "transitions") && (
          <div style={{ display: view === "transitions" ? "contents" : "none" }}>
            <TransitionLab active={view === "transitions"} onOpenDna={openDna} request={labReq} />
          </div>
        )}
        {view === "export" && <Export active onChanged={() => setLibraryRev((r) => r + 1)} />}
      </main>
    </div>
  );
}
