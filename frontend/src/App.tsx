import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  BarChart3,
  BookOpen,
  Clock,
  LogOut,
  MessageSquare,
  Newspaper,
  Play,
  Rss,
  Settings,
} from "lucide-react";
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
import { ThemeToggleButton } from "./lib/theme";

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
    return (
      <div className="flex min-h-screen items-center justify-center text-sm tracking-wide text-stone-500 dark:text-zinc-400">
        Loading newsroom...
      </div>
    );
  }

  if (!user) {
    return <AuthForm onSuccess={(u) => setUser(u)} />;
  }

  const tabs: { id: Tab; label: string; icon: typeof Rss }[] = [
    { id: "sources", label: `Sources (${sources.length})`, icon: Rss },
    { id: "digests", label: `Digests (${digests.length})`, icon: BookOpen },
    { id: "ask", label: "Ask Archive", icon: MessageSquare },
    { id: "quality", label: "Quality", icon: BarChart3 },
    { id: "runs", label: "Job Runs", icon: Activity },
    { id: "settings", label: "Settings", icon: Settings },
  ];

  const todayLabel = new Date().toLocaleDateString("en-US", {
    weekday: "short",
    month: "short",
    day: "numeric",
  });

  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-30 border-b border-stone-200/90 bg-[#f7f4ec]/85 backdrop-blur-xl dark:border-white/10 dark:bg-[#090b10]/80">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-4 py-3.5 sm:px-6">
          <div className="flex items-center gap-3.5">
            <span className="flex h-10 w-10 items-center justify-center rounded-xl border border-amber-300 bg-amber-50 text-amber-800 shadow-sm dark:border-amber-400/35 dark:bg-gradient-to-br dark:from-amber-400/20 dark:to-orange-500/10 dark:text-amber-300 dark:shadow-glow">
              <Newspaper className="h-5 w-5" />
            </span>
            <div>
              <div className="flex items-center gap-2.5">
                <h1 className="font-serif text-2xl tracking-tight text-stone-900 dark:text-zinc-50">
                  News Digest Agent
                </h1>
                <span className="hidden rounded-full border border-stone-300 bg-white px-2.5 py-0.5 font-mono text-[10px] uppercase tracking-wider text-stone-600 sm:inline-flex dark:border-white/10 dark:bg-white/[0.04] dark:text-zinc-400">
                  {todayLabel}
                </span>
              </div>
              <div className="flex flex-wrap items-center gap-2 text-xs text-stone-600 dark:text-zinc-400">
                <span>{user.email}</span>
                <span className="text-stone-400 dark:text-zinc-600">·</span>
                <span className="inline-flex items-center gap-1 font-mono text-[11px] font-medium text-amber-800 dark:text-amber-300/90">
                  <Clock className="h-3 w-3" />
                  {user.digest_time} ({user.timezone})
                </span>
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <ThemeToggleButton />
            <Button type="button" onClick={handleRunNow} disabled={running}>
              <Play className="h-3.5 w-3.5 fill-current" />
              {running ? "Running..." : "Run Digest Now"}
            </Button>
            <Button type="button" variant="secondary" onClick={handleLogout}>
              <LogOut className="h-3.5 w-3.5" />
              Sign out
            </Button>
          </div>
        </div>

        <nav className="mx-auto flex max-w-6xl gap-1.5 overflow-x-auto px-4 pb-3 sm:px-6">
          {tabs.map((t) => {
            const Icon = t.icon;
            const active = tab === t.id;
            return (
              <button
                key={t.id}
                type="button"
                onClick={() => setTab(t.id)}
                className={`inline-flex shrink-0 items-center gap-2 rounded-xl px-3.5 py-2 text-xs font-medium tracking-wide transition ${
                  active
                    ? "border border-stone-900 bg-stone-900 text-amber-50 shadow-sm dark:border-amber-400/35 dark:bg-amber-400/15 dark:text-amber-200"
                    : "border border-transparent text-stone-600 hover:bg-stone-200/60 hover:text-stone-900 dark:text-zinc-400 dark:hover:bg-white/[0.05] dark:hover:text-zinc-100"
                }`}
              >
                <Icon
                  className={`h-3.5 w-3.5 ${
                    active ? "text-amber-300" : "text-stone-500 dark:text-zinc-500"
                  }`}
                />
                {t.label}
              </button>
            );
          })}
        </nav>
      </header>

      <main className="mx-auto max-w-6xl px-4 py-7 sm:px-6">
        {runError && (
          <p
            role="alert"
            className="mb-5 rounded-xl border border-rose-300 bg-rose-50 px-4 py-3 text-sm text-rose-800 dark:border-rose-500/35 dark:bg-rose-500/10 dark:text-rose-200"
          >
            {runError}
          </p>
        )}

        {tab === "sources" && <SourcesTab sources={sources} onReload={loadData} />}
        {tab === "digests" && <DigestsTab digests={digests} onReload={loadData} />}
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
