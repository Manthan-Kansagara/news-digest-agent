import type { JobRunItem } from "../api/client";
import { Badge, Card } from "./ui/primitives";

export function JobRunsTab({ runs }: { runs: JobRunItem[] }) {
  return (
    <Card>
      <h2 className="text-base font-semibold">Recent Job Runs</h2>
      {runs.length === 0 ? (
        <p className="mt-3 text-sm text-slate-500">No job runs recorded yet.</p>
      ) : (
        <div className="mt-4 overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-200 text-xs uppercase text-slate-500">
              <tr>
                <th className="py-2 pr-4">Run</th>
                <th className="py-2 pr-4">Status</th>
                <th className="py-2 pr-4">Started</th>
                <th className="py-2 pr-4">New Articles</th>
                <th className="py-2 pr-4">Summarized</th>
                <th className="py-2 pr-4">Delivery</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {runs.map((run) => (
                <tr key={run.id}>
                  <td className="py-2.5 pr-4 font-medium">#{run.id}</td>
                  <td className="py-2.5 pr-4">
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
                  <td className="py-2.5 pr-4 text-slate-600">
                    {new Date(run.started_at).toLocaleString()}
                  </td>
                  <td className="py-2.5 pr-4">{String(run.stats.new_articles ?? 0)}</td>
                  <td className="py-2.5 pr-4">{String(run.stats.summarized_ok ?? 0)}</td>
                  <td className="py-2.5 pr-4">{String(run.stats.delivery_status ?? "-")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
