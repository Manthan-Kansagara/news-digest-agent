import { useEffect, useState } from "react";
import {
  CalendarRange,
  CheckCircle2,
  ExternalLink,
  Layers,
  Sparkles,
  ThumbsDown,
  ThumbsUp,
} from "lucide-react";
import {
  api,
  type DigestDetail,
  type DigestSummary,
} from "../api/client";
import { Badge, Button, Card } from "./ui/primitives";

export function DigestsTab({
  digests,
  onReload,
}: {
  digests: DigestSummary[];
  onReload?: () => Promise<void>;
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
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-stone-200/90 bg-white/95 px-5 py-4 shadow-panel backdrop-blur-xl dark:border-white/10 dark:bg-[#111520]/80 dark:shadow-panel-dark">
        <div>
          <h2 className="font-serif text-2xl tracking-tight text-stone-900 dark:text-zinc-50">
            Digest History
          </h2>
          <p className="text-xs text-stone-600 dark:text-zinc-400">
            Read your past briefings, or click a time window to catch up on saved stories at once.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {ROLLUP_WINDOWS.map((win) => (
            <Button
              key={win.days}
              type="button"
              variant="secondary"
              onClick={() => handleRollup(win.days)}
              disabled={busyAction}
              className="px-3 py-1.5 text-xs"
            >
              <CalendarRange className="h-3.5 w-3.5 text-amber-700 dark:text-amber-300" />
              {win.label}
            </Button>
          ))}
        </div>
      </div>

      {actionError && (
        <p
          role="alert"
          className="rounded-xl border border-rose-300 bg-rose-50 px-4 py-2.5 text-sm text-rose-800 dark:border-rose-500/35 dark:bg-rose-500/10 dark:text-rose-200"
        >
          {actionError}
        </p>
      )}

      {digests.length === 0 ? (
        <Card className="py-12 text-center">
          <Sparkles className="mx-auto h-7 w-7 text-amber-600 dark:text-amber-400/80" />
          <p className="mt-3 text-sm text-stone-700 dark:text-zinc-300">
            No digests yet. Add at least one source and click <strong>Run Digest Now</strong>.
          </p>
        </Card>
      ) : (
        <div className="grid gap-5 lg:grid-cols-12">
          <Card className="space-y-2 p-3.5 lg:col-span-4">
            <p className="px-2 pb-1 font-mono text-[10px] uppercase tracking-widest text-stone-500 dark:text-zinc-500">
              Editions Archive
            </p>
            {digests.map((d) => {
              const selected = d.id === selectedId;
              return (
                <button
                  key={d.id}
                  type="button"
                  onClick={() => setSelectedId(d.id)}
                  className={`w-full rounded-xl border px-3.5 py-3 text-left transition ${
                    selected
                      ? "border-amber-500/70 bg-amber-50 text-stone-950 shadow-sm dark:border-amber-400/45 dark:bg-gradient-to-r dark:from-amber-400/15 dark:via-amber-500/5 dark:to-transparent dark:text-zinc-50"
                      : "border-stone-200/80 bg-stone-50/70 text-stone-700 hover:border-stone-300 hover:bg-stone-100 dark:border-white/5 dark:bg-white/[0.02] dark:text-zinc-300 dark:hover:border-white/15 dark:hover:bg-white/[0.05]"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm font-semibold">
                      Digest #{d.id} {formatDigestTypeLabel(d.digest_type)}
                    </span>
                    <span className="rounded-full bg-amber-100 px-2 py-0.5 font-mono text-[11px] font-medium text-amber-900 dark:bg-white/[0.06] dark:text-amber-300">
                      {d.item_count} items
                    </span>
                  </div>
                  <div className="mt-1.5 flex items-center justify-between font-mono text-[11px] text-stone-500 dark:text-zinc-400">
                    <span>{new Date(d.created_at).toLocaleDateString()}</span>
                    <span
                      className={
                        d.status === "sent"
                          ? "font-medium text-emerald-700 dark:text-emerald-300"
                          : d.status === "awaiting_approval"
                            ? "font-medium text-amber-800 dark:text-amber-300"
                            : "text-stone-500 dark:text-zinc-400"
                      }
                    >
                      {d.status}
                    </span>
                  </div>
                </button>
              );
            })}
          </Card>

          <Card className="p-6 lg:col-span-8">
            {detail && detail.status === "awaiting_approval" && (
              <div className="mb-6 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-300 bg-amber-50 p-4 dark:border-amber-400/40 dark:bg-amber-400/10">
                <p className="text-sm font-medium text-amber-950 dark:text-amber-200">
                  This digest is awaiting your approval before sending.
                </p>
                <div className="flex gap-2">
                  <Button
                    type="button"
                    onClick={() => handleDigestApproval(true)}
                    disabled={busyAction}
                  >
                    <CheckCircle2 className="h-4 w-4" />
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
              <p className="text-sm text-stone-500 dark:text-zinc-400">Loading digest items...</p>
            ) : !detail || detail.items.length === 0 ? (
              <p className="text-sm text-stone-500 dark:text-zinc-400">
                No items in this digest ({detail?.status}).
              </p>
            ) : (
              <div className="space-y-7 divide-y divide-stone-200 dark:divide-white/10">
                {detail.items.map((item) => (
                  <article key={item.article_id} className="pt-6 first:pt-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone="slate">{item.source_name}</Badge>
                      {item.summary_status === "ok" && (
                        <Badge tone="amber">AI-generated summary</Badge>
                      )}
                      {item.summary_status === "rejected" && (
                        <Badge tone="red">Original Excerpt</Badge>
                      )}
                      {typeof item.faithfulness_score === "number" && (
                        <Badge tone="green">
                          Verified {Math.round(item.faithfulness_score * 100)}%
                        </Badge>
                      )}
                      {item.also_covered_by && item.also_covered_by.length > 0 && (
                        <Badge tone="slate">
                          <Layers className="h-3 w-3 text-amber-700 dark:text-amber-300" />
                          Also covered by: {item.also_covered_by.join(", ")}
                        </Badge>
                      )}
                      {item.topics.map((t) => (
                        <Badge key={t} tone="slate">
                          #{t}
                        </Badge>
                      ))}
                    </div>

                    <h3 className="mt-3 font-serif text-2xl leading-snug tracking-tight text-stone-900 dark:text-zinc-50">
                      {item.headline}
                    </h3>

                    {item.bullets.length > 0 && (
                      <ul className="mt-3 space-y-1.5 pl-4 text-sm leading-relaxed text-stone-700 dark:text-zinc-300">
                        {item.bullets.map((b, i) => (
                          <li key={i} className="list-disc marker:text-amber-600 dark:marker:text-amber-400/80">
                            {b}
                          </li>
                        ))}
                      </ul>
                    )}

                    {item.why_it_matters && (
                      <div className="mt-3.5 rounded-xl border-l-2 border-amber-600 bg-amber-50/70 px-3.5 py-2.5 text-sm text-stone-800 dark:border-amber-400/70 dark:bg-white/[0.03] dark:text-zinc-300">
                        <span className="font-semibold text-amber-900 dark:text-amber-300">
                          Why it matters:{" "}
                        </span>
                        {item.why_it_matters}
                      </div>
                    )}

                    {item.why_this_item && (
                      <p className="mt-2 font-mono text-[11px] text-stone-500 dark:text-zinc-500">
                        Why this item: {item.why_this_item}
                      </p>
                    )}

                    <div className="mt-4 flex flex-wrap items-center justify-between gap-2">
                      <a
                        href={item.url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1.5 text-xs font-medium text-amber-800 underline decoration-amber-600/40 underline-offset-4 hover:text-amber-950 dark:text-amber-300 dark:decoration-amber-400/40 dark:hover:text-amber-200"
                      >
                        Read original <ExternalLink className="h-3.5 w-3.5" />
                      </a>

                      <div className="flex items-center gap-1.5">
                        <Button
                          type="button"
                          variant={item.user_rating === 1 ? "primary" : "secondary"}
                          onClick={() => handleRate(item.article_id, 1)}
                          aria-label={`Thumbs up ${item.headline}`}
                          className="px-2.5 py-1.5 text-xs"
                        >
                          <ThumbsUp className="h-3.5 w-3.5" />
                        </Button>
                        <Button
                          type="button"
                          variant={item.user_rating === -1 ? "danger" : "secondary"}
                          onClick={() => handleRate(item.article_id, -1)}
                          aria-label={`Thumbs down ${item.headline}`}
                          className="px-2.5 py-1.5 text-xs"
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
