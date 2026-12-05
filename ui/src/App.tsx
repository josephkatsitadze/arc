import { useCallback, useEffect, useState } from "react";
import { api, ScanStatus } from "./api";
import Dashboard from "./views/Dashboard";
import Library from "./views/Library";
import Planned from "./views/Planned";

export type ViewId = "dashboard" | "library" | "dna" | "explorer" | "architect" | "transitions" | "critic" | "export";

const NAV: { id: ViewId; label: string; phase?: number }[] = [
  { id: "dashboard", label: "Dashboard" },
  { id: "library", label: "Library" },
  { id: "dna", label: "Track DNA", phase: 3 },
  { id: "explorer", label: "Explorer", phase: 4 },
  { id: "architect", label: "Set Architect", phase: 5 },
  { id: "transitions", label: "Transition Lab", phase: 6 },
  { id: "critic", label: "Set Critic", phase: 7 },
  { id: "export", label: "Export", phase: 8 },
];

export default function App() {
  const [view, setView] = useState<ViewId>("library");
  const [engine, setEngine] = useState<"connecting" | "up" | "down">("connecting");
  const [version, setVersion] = useState("");
  const [scan, setScan] = useState<ScanStatus | null>(null);
  const [libraryRev, setLibraryRev] = useState(0); // bump to make views refetch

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
      const s = await api.scanStatus();
      setScan((prev) => {
        if (prev?.busy && !s.busy) setLibraryRev((r) => r + 1);
        return s;
      });
      return s.busy;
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
        <div className="boot-mark">DJ Intelligence</div>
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

  const nav = NAV.find((n) => n.id === view)!;
  return (
    <div className="shell">
      <aside className="sidebar" data-tauri-drag-region>
        <div className="brand" data-tauri-drag-region>
          <span className="brand-mark" />
          <div>
            <div className="brand-name">DJ Intelligence</div>
            <div className="brand-sub">engine {version} · local</div>
          </div>
        </div>
        <nav>
          {NAV.map((n, i) => (
            <button key={n.id} className={"nav-item" + (view === n.id ? " active" : "") + (n.phase ? " planned" : "")} onClick={() => setView(n.id)}>
              <span className="nav-num">{String(i + 1).padStart(2, "0")}</span>
              <span>{n.label}</span>
              {n.phase && <span className="nav-phase">P{n.phase}</span>}
            </button>
          ))}
        </nav>
        <div className="sidebar-foot">
          {scan?.busy ? (
            <div className="scan-mini">
              <div className="scan-mini-label">
                <span className="pulse" /> Scanning {scan.processed}/{scan.total || "…"}
              </div>
              <div className="bar"><div style={{ width: `${scan.total ? (100 * scan.processed) / scan.total : 0}%` }} /></div>
            </div>
          ) : (
            <div className="dim small">Offline · files read-only</div>
          )}
        </div>
      </aside>
      <main className="main">
        {view === "dashboard" && <Dashboard scan={scan} rev={libraryRev} onScan={startScan} onChanged={() => setLibraryRev((r) => r + 1)} onOpenLibrary={() => setView("library")} />}
        {view === "library" && <Library rev={libraryRev} onScan={() => startScan()} goDashboard={() => setView("dashboard")} />}
        {nav.phase && <Planned id={view} label={nav.label} phase={nav.phase} />}
      </main>
    </div>
  );
}
