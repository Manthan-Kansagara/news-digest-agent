import { useState, type FormEvent } from "react";
import { Globe, Pause, Play, Radio, Rss, Trash2 } from "lucide-react";
import { api, type SourceItem, type SourcePreview } from "../api/client";
import { Badge, Button, Card, Input } from "./ui/primitives";

function statusTone(status: string): "green" | "amber" | "red" | "slate" {
  if (status === "active") return "green";
  if (status === "paused" || status === "pending_approval") return "amber";
  if (status === "failing" || status === "rejected") return "red";
  return "slate";
}

export function SourcesTab({
  sources,
  onReload,
}: {
  sources: SourceItem[];
  onReload: () => Promise<void>;
}) {
  const [urlInput, setUrlInput] = useState("");
  const [selectorInput, setSelectorInput] = useState("");
  const [preview, setPreview] = useState<SourcePreview | null>(null);
  const [customName, setCustomName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function handlePreview(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setPreview(null);
    setBusy(true);
    try {
      const trimmedSelector = selectorInput.trim();
      const data = trimmedSelector
        ? await api.previewSource(urlInput, trimmedSelector)
        : await api.previewSource(urlInput);
      setPreview(data);
      setCustomName(data.feed_title);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not preview URL");
    } finally {
      setBusy(false);
    }
  }

  async function handleConfirmAdd() {
    if (!preview) return;
    setError(null);
    setBusy(true);
    try {
      const effectiveSelector = preview.scrape_selector ?? (selectorInput.trim() || null);
      const isWeb = preview.source_type === "web";
      await api.createSource({
        name: customName || preview.feed_title,
        feed_url: preview.feed_url,
        site_url: preview.site_url,
        ...(isWeb ? { source_type: "web" as const } : {}),
        ...(effectiveSelector ? { scrape_selector: effectiveSelector } : {}),
      });
      setPreview(null);
      setUrlInput("");
      setSelectorInput("");
      setCustomName("");
      await onReload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save source");
    } finally {
      setBusy(false);
    }
  }

  async function handleToggle(src: SourceItem) {
    const nextStatus = src.status === "paused" ? "active" : "paused";
    await api.updateSource(src.id, { status: nextStatus });
    await onReload();
  }

  async function handleDelete(src: SourceItem) {
    await api.deleteSource(src.id);
    await onReload();
  }

  async function handleApprove(src: SourceItem) {
    await api.approveSource(src.id);
    await onReload();
  }

  async function handleReject(src: SourceItem) {
    await api.rejectSource(src.id);
    await onReload();
  }

  return (
    <div className="space-y-6">
      <Card className="relative overflow-hidden">
        <div className="pointer-events-none absolute inset-x-0 top-0 h-px bg-gradient-to-r from-transparent via-amber-500/50 to-transparent" />
        <div className="flex items-center gap-2.5">
          <Radio className="h-4 w-4 text-amber-700 dark:text-amber-400" />
          <h2 className="font-serif text-2xl tracking-tight text-stone-900 dark:text-zinc-50">
            Add a News Source
          </h2>
        </div>
        <p className="mt-1 text-sm text-stone-600 dark:text-zinc-400">
          Paste any news website, blog, or publication link below. We automatically find its latest
          articles and let you preview 3 headlines before adding it to your daily briefing.
        </p>

        <form onSubmit={handlePreview} className="mt-4 space-y-2.5">
          <div className="flex flex-col gap-3 sm:flex-row">
            <Input
              aria-label="Website or feed URL"
              placeholder="https://simonwillison.net"
              value={urlInput}
              onChange={(e) => setUrlInput(e.target.value)}
              required
            />
            <Button type="submit" disabled={busy} className="shrink-0">
              {busy ? "Checking..." : "Preview Feed"}
            </Button>
          </div>
          <Input
            aria-label="Optional page section rule"
            placeholder="Optional: specific section rule (only needed if a site layout looks unusual)"
            value={selectorInput}
            onChange={(e) => setSelectorInput(e.target.value)}
            className="text-xs"
          />
        </form>

        {error && (
          <p
            role="alert"
            className="mt-3 rounded-xl border border-rose-300 bg-rose-50 px-3.5 py-2.5 text-sm text-rose-800 dark:border-rose-500/35 dark:bg-rose-500/10 dark:text-rose-200"
          >
            {error}
          </p>
        )}

        {preview && (
          <div className="mt-5 rounded-xl border border-amber-300 bg-amber-50/50 p-4 dark:border-amber-400/30 dark:bg-[#0b0e16]/90">
            <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
              <div className="flex-1">
                <label
                  className="mb-1.5 block text-xs font-medium text-stone-700 dark:text-zinc-300"
                  htmlFor="src-name"
                >
                  Source Name
                </label>
                <Input
                  id="src-name"
                  value={customName}
                  onChange={(e) => setCustomName(e.target.value)}
                />
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <Badge tone={preview.source_type === "web" ? "amber" : "green"}>
                    {preview.source_type === "web" ? "Website Articles" : "Live News Feed"}
                  </Badge>
                  <p className="font-mono text-xs text-stone-600 dark:text-zinc-400">
                    {preview.feed_url}
                  </p>
                </div>
              </div>
              <div className="flex gap-2">
                <Button type="button" onClick={handleConfirmAdd} disabled={busy}>
                  Confirm & Add
                </Button>
                <Button type="button" variant="secondary" onClick={() => setPreview(null)}>
                  Cancel
                </Button>
              </div>
            </div>

            <div className="mt-4 border-t border-stone-200 pt-3 dark:border-white/10">
              <p className="font-mono text-[11px] font-medium uppercase tracking-widest text-stone-500 dark:text-zinc-400">
                Latest 3 headlines
              </p>
              <ul className="mt-2 space-y-1.5 pl-4 text-sm text-stone-800 dark:text-zinc-200">
                {preview.latest_titles.map((title) => (
                  <li key={title} className="list-disc marker:text-amber-600 dark:marker:text-amber-400">
                    {title}
                  </li>
                ))}
              </ul>
            </div>
          </div>
        )}
      </Card>

      <Card>
        <div className="flex items-center justify-between">
          <h2 className="font-serif text-2xl tracking-tight text-stone-900 dark:text-zinc-50">
            Your Sources ({sources.length})
          </h2>
        </div>

        {sources.length === 0 ? (
          <p className="mt-3 text-sm text-stone-500 dark:text-zinc-400">
            No sources yet. Add one above to get started.
          </p>
        ) : (
          <div className="mt-4 divide-y divide-stone-200 dark:divide-white/10">
            {sources.map((src) => (
              <div
                key={src.id}
                className="flex flex-col justify-between gap-3 py-3.5 sm:flex-row sm:items-center"
              >
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    {src.type === "web" ? (
                      <Globe className="h-3.5 w-3.5 text-amber-700 dark:text-amber-300" />
                    ) : (
                      <Rss className="h-3.5 w-3.5 text-emerald-700 dark:text-emerald-400" />
                    )}
                    <span className="font-semibold text-stone-900 dark:text-zinc-100">
                      {src.name}
                    </span>
                    <Badge tone={statusTone(src.status)}>{src.status}</Badge>
                    {src.type === "web" && <Badge tone="slate">Website</Badge>}
                    {src.consecutive_failures > 0 && (
                      <span className="font-mono text-xs font-medium text-rose-700 dark:text-rose-300">
                        {src.consecutive_failures} failures
                      </span>
                    )}
                  </div>
                  <p className="mt-1 truncate font-mono text-xs text-stone-600 dark:text-zinc-400">
                    {src.feed_url}
                    {src.scrape_selector ? ` · rule: ${src.scrape_selector}` : ""}
                  </p>
                  {src.last_checked_at && (
                    <p className="mt-0.5 text-xs text-stone-500 dark:text-zinc-500">
                      Last checked: {new Date(src.last_checked_at).toLocaleString()}
                    </p>
                  )}
                </div>

                <div className="flex shrink-0 items-center gap-2">
                  {src.status === "pending_approval" ? (
                    <>
                      <Button type="button" onClick={() => handleApprove(src)}>
                        Approve
                      </Button>
                      <Button type="button" variant="danger" onClick={() => handleReject(src)}>
                        Reject
                      </Button>
                    </>
                  ) : (
                    <Button
                      type="button"
                      variant="secondary"
                      onClick={() => handleToggle(src)}
                      aria-label={
                        src.status === "paused" ? `Resume ${src.name}` : `Pause ${src.name}`
                      }
                    >
                      {src.status === "paused" ? (
                        <>
                          <Play className="h-3.5 w-3.5" /> Resume
                        </>
                      ) : (
                        <>
                          <Pause className="h-3.5 w-3.5" /> Pause
                        </>
                      )}
                    </Button>
                  )}
                  <Button
                    type="button"
                    variant="ghost"
                    onClick={() => handleDelete(src)}
                    aria-label={`Delete ${src.name}`}
                  >
                    <Trash2 className="h-4 w-4 text-rose-600 dark:text-rose-400" />
                  </Button>
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}
