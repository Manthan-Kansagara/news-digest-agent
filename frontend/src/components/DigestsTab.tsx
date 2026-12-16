import { useEffect, useState } from "react";
import { CalendarRange, ExternalLink, RefreshCw, ThumbsDown, ThumbsUp } from "lucide-react";
import {
  api,
  type DigestDetail,
  type DigestSummary,
} from "../api/client";
import { Badge, Button, Card } from "./ui/primitives";

export function DigestsTab({
  digests,
  onRunNow,
  onReload,
  running,
}: {
  digests: DigestSummary[];
  onRunNow: () => Promise<void>;
  onReload?: () => Promise<void>;
  running: boolean;
}) {
  const [selectedId, setSelectedId] = useState<number | null>(digests[0]?.id ?? null);
  const [detail, setDetail] = useState<DigestDetail | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [busyAction, setBusyAction] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const ROLLUP_WINDOWS: Array<{ days: number; label: string }> = [
    { days: 1, label: "24 Hours" },
    { days: 2, label: "2 Days" },
    { days: 7, label: "1 Week" },
    { days: 30, label: "1 Month" },
  ];

  function formatDigestTypeLabel(dtype?: string): string {
    if (!dtype || dtype === "daily") return "";
    if (dtype === "24h") return "(24h)";
    if (dtype === "2d") return "(2 Days)";
    if (dtype === "weekly") return "(Weekly)";
    if (dtype === "monthly") return "(Monthly)";
    return `(${dtype})`;
  }

  useEffect(() => {
    if (digests.length > 0 && (selectedId === null || !digests.some((d) => d.id === selectedId))) {
      setSelectedId(digests[0].id);
    }
  }, [digests, selectedId]);

  useEffect(() => {
    if (selectedId === null) {
      setDetail(null);
      return;
    }
    let cancelled = false;
    setLoadingDetail(true);
    api
      .getDigest(selectedId)
      .then((res) => {
        if (!cancelled) setDetail(res);
      })
      .finally(() => {
        if (!cancelled) setLoadingDetail(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedId]);

  async function handleRate(articleId: number, rating: 1 | -1) {
    await api.submitFeedback(articleId, rating);
    setDetail((prev) =>
      prev
        ? {
            ...prev,
            items: prev.items.map((item) =>
              item.article_id === articleId ? { ...item, user_rating: rating } : item
            ),
          }
        : prev
    );
  }

  async function handleRollup(days: number) {
    setBusyAction(true);
    setActionError(null);
    try {
      const created =
        days === 7 ? await api.generateWeeklyDigest() : await api.generateRollupDigest(days);
      if (onReload) await onReload();
      setSelectedId(created.id);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Could not build roll-up digest");
    } finally {
      setBusyAction(false);
    }
  }

  async function handleDigestApproval(approved: boolean) {
    if (!detail) return;
    setBusyAction(true);
    setActionError(null);
    try {
      if (approved) {
        await api.approveDigest(detail.id);
      } else {
        await api.rejectDigest(detail.id);
      }
      if (onReload) await onReload();
      const updated = await api.getDigest(detail.id);
      setDetail(updated);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed updating digest approval");
    } finally {
      setBusyAction(false);
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-base font-semibold">Digest History</h2>
        <div className="flex flex-wrap items-center gap-2">
          {ROLLUP_WINDOWS.map((win) => (
            <Button
              key={win.days}
              type="button"
              variant="secondary"
              onClick={() => handleRollup(win.days)}
              disabled={busyAction}
            >
              <CalendarRange className="h-4 w-4" />
              {win.label}
            </Button>
          ))}
          <Button type="button" onClick={onRunNow} disabled={running}>
            <RefreshCw className={`h-4 w-4 ${running ? "animate-spin" : ""}`} />
            {running ? "Running pipeline..." : "Run Now"}
          </Button>
        </div>
      </div>

      {actionError && (
        <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">
          {actionError}
        </p>
      )}

      {digests.length === 0 ? (
        <Card>
          <p className="text-sm text-slate-600">
            No digests yet. Add at least one source and click <strong>Run Now</strong>.
          </p>
        </Card>
      ) : (
        <div className="grid gap-4 md:grid-cols-3">
          <Card className="space-y-2 md:col-span-1">
            {digests.map((d) => (
              <button
                key={d.id}
                type="button"
                onClick={() => setSelectedId(d.id)}
                className={`w-full rounded-lg border px-3 py-2.5 text-left text-sm transition ${
                  d.id === selectedId
                    ? "border-slate-900 bg-slate-900 text-white"
                    : "border-slate-200 bg-white text-slate-800 hover:bg-slate-50"
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className="font-medium">
                    Digest #{d.id} {formatDigestTypeLabel(d.digest_type)}
                  </span>
                  <span className="text-xs opacity-80">{d.item_count} items</span>
                </div>
                <div className="mt-1 flex items-center justify-between text-xs opacity-75">
                  <span>{new Date(d.created_at).toLocaleDateString()}</span>
                  <span>{d.status}</span>
                </div>
              </button>
            ))}
          </Card>

          <Card className="md:col-span-2">
            {detail && detail.status === "awaiting_approval" && (
              <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-200 bg-amber-50 p-3">
                <p className="text-sm font-medium text-amber-900">
                  This digest is awaiting your approval before sending.
                </p>
                <div className="flex gap-2">
                  <Button
                    type="button"
                    onClick={() => handleDigestApproval(true)}
                    disabled={busyAction}
                  >
                    Approve & Send
                  </Button>
                  <Button
                    type="button"
                    variant="danger"
                    onClick={() => handleDigestApproval(false)}
                    disabled={busyAction}
                  >
                    Reject
                  </Button>
                </div>
              </div>
            )}

            {loadingDetail ? (
              <p className="text-sm text-slate-500">Loading digest items...</p>
            ) : !detail || detail.items.length === 0 ? (
              <p className="text-sm text-slate-500">No items in this digest ({detail?.status}).</p>
            ) : (
              <div className="space-y-5 divide-y divide-slate-200">
                {detail.items.map((item) => (
                  <article key={item.article_id} className="pt-4 first:pt-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone="slate">{item.source_name}</Badge>
                      {item.summary_status === "ok" && (
                        <Badge tone="amber">AI-generated summary</Badge>
                      )}
                      {item.summary_status === "rejected" && (
                        <Badge tone="red">Extractive fallback</Badge>
                      )}
                      {typeof item.faithfulness_score === "number" && (
                        <Badge tone="green">
                          Faithfulness {Math.round(item.faithfulness_score * 100)}%
                        </Badge>
                      )}
                      {item.also_covered_by && item.also_covered_by.length > 0 && (
                        <Badge tone="slate">
                          Also covered by: {item.also_covered_by.join(", ")}
                        </Badge>
                      )}
                      {item.topics.map((t) => (
                        <Badge key={t}>{t}</Badge>
                      ))}
                    </div>

                    <h3 className="mt-2 text-base font-semibold text-slate-900">{item.headline}</h3>

                    {item.bullets.length > 0 && (
                      <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-slate-700">
                        {item.bullets.map((b, i) => (
                          <li key={i}>{b}</li>
                        ))}
                      </ul>
                    )}

                    {item.why_it_matters && (
                      <p className="mt-2 text-sm text-slate-600">
                        <strong className="text-slate-800">Why it matters:</strong>{" "}
                        {item.why_it_matters}
                      </p>
                    )}

                    {item.why_this_item && (
                      <p className="mt-1.5 text-xs text-slate-500">
                        <strong>Why this item:</strong> {item.why_this_item}
                      </p>
                    )}

                    <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
                      <a
                        href={item.url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-xs font-medium text-slate-700 underline hover:text-slate-900"
                      >
                        Read original <ExternalLink className="h-3.5 w-3.5" />
                      </a>

                      <div className="flex items-center gap-1.5">
                        <Button
                          type="button"
                          variant={item.user_rating === 1 ? "primary" : "secondary"}
                          onClick={() => handleRate(item.article_id, 1)}
                          aria-label={`Thumbs up ${item.headline}`}
                          className="px-2.5 py-1 text-xs"
                        >
                          <ThumbsUp className="h-3.5 w-3.5" />
                        </Button>
                        <Button
                          type="button"
                          variant={item.user_rating === -1 ? "danger" : "secondary"}
                          onClick={() => handleRate(item.article_id, -1)}
                          aria-label={`Thumbs down ${item.headline}`}
                          className="px-2.5 py-1 text-xs"
                        >
                          <ThumbsDown className="h-3.5 w-3.5" />
                        </Button>
                      </div>
                    </div>
                  </article>
                ))}
              </div>
            )}
          </Card>
        </div>
      )}
    </div>
  );
}
