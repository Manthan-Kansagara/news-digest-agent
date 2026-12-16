import { Activity } from "lucide-react";
import type { JobRunItem } from "../api/client";
import { Badge, Card } from "./ui/primitives";

export function JobRunsTab({ runs }: { runs: JobRunItem[] }) {
  return (
    <Card>
      <div className="flex items-center gap-2.5">
        <Activity className="h-4 w-4 text-amber-700 dark:text-amber-400" />
        <h2 className="font-serif text-2xl tracking-tight text-stone-900 dark:text-zinc-50">
          Recent Job Runs
        </h2>
      </div>
      {runs.length === 0 ? (
        <p className="mt-3 text-sm text-stone-500 dark:text-zinc-400">No job runs recorded yet.</p>
      ) : (
        <div className="mt-4 overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-stone-200 font-mono text-[11px] uppercase tracking-wider text-stone-500 dark:border-white/10 dark:text-zinc-400">
              <tr>
                <th className="py-2.5 pr-4">Run</th>
                <th className="py-2.5 pr-4">Status</th>
                <th className="py-2.5 pr-4">Started</th>
                <th className="py-2.5 pr-4">New Articles</th>
                <th className="py-2.5 pr-4">Summarized</th>
                <th className="py-2.5 pr-4">Cost</th>
                <th className="py-2.5 pr-4">Delivery</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-stone-200/80 dark:divide-white/[0.06]">
              {runs.map((run) => {
                const cost = Number(run.stats.cost_estimate ?? 0);
                return (
                  <tr key={run.id} className="transition hover:bg-stone-50 dark:hover:bg-white/[0.02]">
                    <td className="py-3 pr-4 font-mono font-medium text-amber-800 dark:text-amber-300">
                      #{run.id}
                    </td>
                    <td className="py-3 pr-4">
                      <Badge
                        tone={
                          run.status === "ok"
                            ? "green"
                            : run.status === "partial"
                              ? "amber"
                              : "red"
                        }
                      >
                        {run.status}
                      </Badge>
                    </td>
                    <td className="py-3 pr-4 font-mono text-xs text-stone-600 dark:text-zinc-400">
                      {new Date(run.started_at).toLocaleString()}
                    </td>
                    <td className="py-3 pr-4 font-mono text-stone-800 dark:text-zinc-200">
                      {String(run.stats.new_articles ?? 0)}
                    </td>
                    <td className="py-3 pr-4 font-mono text-stone-800 dark:text-zinc-200">
                      {String(run.stats.summarized_ok ?? 0)}
                    </td>
                    <td className="py-3 pr-4 font-mono text-xs text-amber-800 dark:text-amber-200/90">
                      ${cost.toFixed(5)}
                    </td>
                    <td className="py-3 pr-4 font-mono text-xs text-stone-700 dark:text-zinc-300">
                      {String(run.stats.delivery_status ?? "-")}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
