import { useState, type FormEvent } from "react";
import { ExternalLink, MessageSquare } from "lucide-react";
import { api, type AskResponse } from "../api/client";
import { Badge, Button, Card, Input } from "./ui/primitives";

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
    <div className="space-y-4">
      <Card>
        <div className="flex items-center gap-2">
          <MessageSquare className="h-4 w-4 text-slate-700" />
          <h2 className="text-base font-semibold">Ask Your News Archive</h2>
        </div>
        <p className="mt-1 text-sm text-slate-600">
          Searches stored articles and summaries using hybrid vector + keyword retrieval. Answers
          include citations and abstain when the archive does not support a claim.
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
            {loading ? "Searching..." : "Ask Archive"}
          </Button>
        </form>

        {error && (
          <p role="alert" className="mt-3 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">
            {error}
          </p>
        )}
      </Card>

      {result && (
        <Card>
          <div className="flex items-center gap-2">
            <Badge tone={result.abstained ? "amber" : "green"}>
              {result.abstained ? "Abstained (insufficient evidence)" : "Grounded answer"}
            </Badge>
          </div>
          <p className="mt-3 whitespace-pre-line text-sm text-slate-800">{result.answer}</p>

          {result.citations.length > 0 && (
            <div className="mt-4 border-t border-slate-200 pt-3">
              <p className="text-xs font-medium uppercase tracking-wide text-slate-500">
                Citations
              </p>
              <ul className="mt-2 space-y-1.5">
                {result.citations.map((c) => (
                  <li key={c.article_id} className="text-sm">
                    <a
                      href={c.url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 font-medium text-slate-800 underline hover:text-slate-950"
                    >
                      [{c.source_name}] {c.title}
                      <ExternalLink className="h-3.5 w-3.5" />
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
