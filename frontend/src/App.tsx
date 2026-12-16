import { useCallback, useEffect, useState } from "react";
import {
  api,
  type DigestSummary,
  type JobRunItem,
  type QualityDashboardResponse,
  type SourceItem,
  type UserProfile,
  tryRefreshSession,
} from "./api/client";
import { AuthForm } from "./components/AuthForm";
import { AskTab } from "./components/AskTab";
import { DigestsTab } from "./components/DigestsTab";
import { JobRunsTab } from "./components/JobRunsTab";
import { QualityDashboardTab } from "./components/QualityDashboardTab";
import { SettingsTab } from "./components/SettingsTab";
import { SourcesTab } from "./components/SourcesTab";
import { Button } from "./components/ui/primitives";

type Tab = "digests" | "sources" | "ask" | "quality" | "settings" | "runs";

export function App() {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [booting, setBooting] = useState(true);
  const [tab, setTab] = useState<Tab>("sources");
  const [sources, setSources] = useState<SourceItem[]>([]);
  const [digests, setDigests] = useState<DigestSummary[]>([]);
  const [jobRuns, setJobRuns] = useState<JobRunItem[]>([]);
  const [qualityMetrics, setQualityMetrics] = useState<QualityDashboardResponse | null>(null);
  const [running, setRunning] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    const [srcList, digestList, runsList, qual] = await Promise.all([
      api.listSources(),
      api.listDigests(),
      api.listJobRuns(),
      api.getQualityMetrics(),
    ]);
    setSources(srcList);
    setDigests(digestList);
    setJobRuns(runsList);
    setQualityMetrics(qual);
  }, []);

  useEffect(() => {
    tryRefreshSession()
      .then((res) => {
        if (res) setUser(res.user);
      })
      .finally(() => setBooting(false));
  }, []);

  useEffect(() => {
    if (user) {
      loadData().catch(() => {
        // handled per tab if needed
      });
    }
  }, [user, loadData]);

  async function handleRunNow() {
    setRunning(true);
    setRunError(null);
    try {
      await api.runDigestNow();
      await loadData();
      setTab("digests");
    } catch (err) {
      setRunError(err instanceof Error ? err.message : "Failed to run digest");
    } finally {
      setRunning(false);
    }
  }

  function clearLocalSession() {
    setUser(null);
    setSources([]);
    setDigests([]);
    setJobRuns([]);
    setQualityMetrics(null);
  }

  async function handleLogout() {
    await api.logout();
    clearLocalSession();
  }

  if (booting) {
    return <div className="p-8 text-center text-sm text-slate-500">Loading...</div>;
  }

  if (!user) {
    return <AuthForm onSuccess={(u) => setUser(u)} />;
  }

  const tabs: { id: Tab; label: string }[] = [
    { id: "sources", label: `Sources (${sources.length})` },
    { id: "digests", label: `Digests (${digests.length})` },
    { id: "ask", label: "Ask Archive" },
    { id: "quality", label: "Quality" },
    { id: "runs", label: "Job Runs" },
    { id: "settings", label: "Settings" },
  ];

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-5xl items-center justify-between px-4 py-3.5">
          <div>
            <h1 className="text-lg font-semibold text-slate-900">News Digest Agent</h1>
            <p className="text-xs text-slate-500">{user.email}</p>
          </div>
          <div className="flex items-center gap-2">
            <Button type="button" onClick={handleRunNow} disabled={running}>
              {running ? "Running..." : "Run Digest Now"}
            </Button>
            <Button type="button" variant="secondary" onClick={handleLogout}>
              Sign out
            </Button>
          </div>
        </div>
        <nav className="mx-auto flex max-w-5xl gap-2 px-4 pb-2">
          {tabs.map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => setTab(t.id)}
              className={`rounded-lg px-3 py-1.5 text-sm font-medium transition ${
                tab === t.id
                  ? "bg-slate-900 text-white"
                  : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
              }`}
            >
              {t.label}
            </button>
          ))}
        </nav>
      </header>

      <main className="mx-auto max-w-5xl px-4 py-6">
        {runError && (
          <p role="alert" className="mb-4 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">
            {runError}
          </p>
        )}

        {tab === "sources" && <SourcesTab sources={sources} onReload={loadData} />}
        {tab === "digests" && (
          <DigestsTab
            digests={digests}
            onRunNow={handleRunNow}
            onReload={loadData}
            running={running}
          />
        )}
        {tab === "ask" && <AskTab />}
        {tab === "quality" && <QualityDashboardTab metrics={qualityMetrics} />}
        {tab === "runs" && <JobRunsTab runs={jobRuns} />}
        {tab === "settings" && (
          <SettingsTab
            profile={user}
            onUpdated={setUser}
            onAccountDeleted={clearLocalSession}
          />
        )}
      </main>
    </div>
  );
}

export default App;
