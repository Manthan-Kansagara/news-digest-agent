import { useState, type FormEvent } from "react";
import { ExternalLink, MessageSquare, Sparkles } from "lucide-react";
import { api, type AskResponse } from "../api/client";
import { Badge, Button, Card, Input } from "./ui/primitives";

const SAMPLE_QUESTIONS = [
  "What repo rate did RBI hold?",
  "Summarize key tech & AI updates from this week",
  "Who won the 2026 FIFA World Cup?",
];

export function AskTab() {
  const [question, setQuestion] = useState("");
  const [result, setResult] = useState<AskResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function handleAsk(e: FormEvent) {
    e.preventDefault();
    if (!question.trim()) return;
    setLoading(true);
    setError(null);
    try {
      const res = await api.askArchive(question.trim());
      setResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to query archive");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="space-y-5">
      <Card className="relative overflow-hidden">
        <div className="pointer-events-none absolute inset-x-0 top-0 h-px bg-gradient-to-r from-transparent via-amber-500/50 to-transparent" />
        <div className="flex items-center gap-2.5">
          <MessageSquare className="h-4 w-4 text-amber-700 dark:text-amber-400" />
          <h2 className="font-serif text-2xl tracking-tight text-stone-900 dark:text-zinc-50">
            Ask Your News Archive
          </h2>
        </div>
        <p className="mt-1 text-sm text-stone-600 dark:text-zinc-400">
          Ask any question about news you have already received. Every answer cites the exact
          articles it came from, or tells you honestly if your saved news does not cover it.
        </p>

        <form onSubmit={handleAsk} className="mt-4 flex flex-col gap-3 sm:flex-row">
          <Input
            aria-label="Archive question"
            placeholder="What did RBI decide about the repo rate?"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            required
          />
          <Button type="submit" disabled={loading} className="shrink-0">
            <Sparkles className="h-3.5 w-3.5" />
            {loading ? "Searching..." : "Ask Archive"}
          </Button>
        </form>

        <div className="mt-3 flex flex-wrap items-center gap-2">
          <span className="font-mono text-[10px] uppercase tracking-wider text-stone-500 dark:text-zinc-500">
            Try:
          </span>
          {SAMPLE_QUESTIONS.map((sample) => (
            <button
              key={sample}
              type="button"
              onClick={() => setQuestion(sample)}
              className="rounded-full border border-stone-300 bg-stone-50 px-3 py-1 text-xs text-stone-700 transition hover:border-amber-500 hover:bg-amber-50 hover:text-amber-900 dark:border-white/10 dark:bg-white/[0.03] dark:text-zinc-300 dark:hover:border-amber-400/40 dark:hover:bg-white/[0.06] dark:hover:text-amber-200"
            >
              {sample}
            </button>
          ))}
        </div>

        {error && (
          <p
            role="alert"
            className="mt-3 rounded-xl border border-rose-300 bg-rose-50 px-3.5 py-2.5 text-sm text-rose-800 dark:border-rose-500/35 dark:bg-rose-500/10 dark:text-rose-200"
          >
            {error}
          </p>
        )}
      </Card>

      {result && (
        <Card className="p-6">
          <div className="flex items-center gap-2">
            <Badge tone={result.abstained ? "amber" : "green"}>
              {result.abstained ? "Abstained (insufficient evidence)" : "Grounded answer"}
            </Badge>
          </div>
          <p className="mt-3.5 whitespace-pre-line text-sm leading-relaxed text-stone-800 dark:text-zinc-200">
            {result.answer}
          </p>

          {result.citations.length > 0 && (
            <div className="mt-5 border-t border-stone-200 pt-4 dark:border-white/10">
              <p className="font-mono text-[11px] font-medium uppercase tracking-widest text-stone-500 dark:text-zinc-400">
                Citations
              </p>
              <ul className="mt-2.5 grid gap-2 sm:grid-cols-2">
                {result.citations.map((c) => (
                  <li key={c.article_id}>
                    <a
                      href={c.url}
                      target="_blank"
                      rel="noreferrer"
                      className="flex items-center justify-between gap-2 rounded-xl border border-stone-200 bg-stone-50 px-3.5 py-2.5 text-xs font-medium text-stone-800 transition hover:border-amber-500 hover:bg-amber-50/70 hover:text-amber-950 dark:border-white/10 dark:bg-white/[0.03] dark:text-zinc-200 dark:hover:border-amber-400/40 dark:hover:text-amber-200"
                    >
                      <span className="truncate">
                        [{c.source_name}] {c.title}
                      </span>
                      <ExternalLink className="h-3.5 w-3.5 shrink-0 text-amber-700 dark:text-amber-300" />
                    </a>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </Card>
      )}
    </div>
  );
}
