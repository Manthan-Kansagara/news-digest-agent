import { useState, type FormEvent } from "react";
import { Pause, Play, Trash2 } from "lucide-react";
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
      <Card>
        <h2 className="text-base font-semibold">Add a News Source</h2>
        <p className="mt-1 text-sm text-slate-600">
          Paste any website or RSS/Atom URL. If a site has no RSS feed, we automatically check
          robots.txt and fall back to sitemap or article-link scraping (or your CSS selector).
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
            aria-label="Optional CSS selector for non-RSS sites"
            placeholder="Optional CSS selector (e.g. article h2 a) for sites without RSS"
            value={selectorInput}
            onChange={(e) => setSelectorInput(e.target.value)}
          />
        </form>

        {error && (
          <p role="alert" className="mt-3 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">
            {error}
          </p>
        )}

        {preview && (
          <div className="mt-4 rounded-lg border border-slate-200 bg-slate-50 p-4">
            <div className="flex flex-col gap-3 sm:flex-row sm:items-end">
              <div className="flex-1">
                <label className="mb-1 block text-xs font-medium text-slate-700" htmlFor="src-name">
                  Source Name
                </label>
                <Input
                  id="src-name"
                  value={customName}
                  onChange={(e) => setCustomName(e.target.value)}
                />
                <div className="mt-1 flex flex-wrap items-center gap-2">
                  <Badge tone={preview.source_type === "web" ? "amber" : "green"}>
                    {preview.source_type === "web" ? "Web Scrape (robots.txt OK)" : "RSS / Atom"}
                  </Badge>
                  <p className="text-xs text-slate-500">Target: {preview.feed_url}</p>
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

            <div className="mt-3">
              <p className="text-xs font-medium uppercase tracking-wide text-slate-500">
                Latest 3 headlines
              </p>
              <ul className="mt-1.5 list-disc space-y-1 pl-5 text-sm text-slate-700">
                {preview.latest_titles.map((title) => (
                  <li key={title}>{title}</li>
                ))}
              </ul>
            </div>
          </div>
        )}
      </Card>

      <Card>
        <h2 className="text-base font-semibold">Your Sources ({sources.length})</h2>
        {sources.length === 0 ? (
          <p className="mt-3 text-sm text-slate-500">No sources yet. Add one above to get started.</p>
        ) : (
          <div className="mt-4 divide-y divide-slate-200">
            {sources.map((src) => (
              <div
                key={src.id}
                className="flex flex-col justify-between gap-3 py-3 sm:flex-row sm:items-center"
              >
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="font-medium text-slate-900">{src.name}</span>
                    <Badge tone={statusTone(src.status)}>{src.status}</Badge>
                    {src.type === "web" && <Badge tone="slate">Web Scrape</Badge>}
                    {src.consecutive_failures > 0 && (
                      <span className="text-xs text-red-600">
                        {src.consecutive_failures} failures
                      </span>
                    )}
                  </div>
                  <p className="truncate text-xs text-slate-500">
                    {src.feed_url}
                    {src.scrape_selector ? ` · selector: ${src.scrape_selector}` : ""}
                  </p>
                  {src.last_checked_at && (
                    <p className="text-xs text-slate-400">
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
                    <Trash2 className="h-4 w-4 text-red-600" />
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
