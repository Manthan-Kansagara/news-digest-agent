import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { QualityDashboardResponse } from "../api/client";
import { Card } from "./ui/primitives";

export function QualityDashboardTab({ metrics }: { metrics: QualityDashboardResponse | null }) {
  if (!metrics) {
    return (
      <Card>
        <p className="text-sm text-slate-500">Loading quality telemetry...</p>
      </Card>
    );
  }

  const digestChartData = metrics.digests.map((d) => ({
    label: `#${d.digest_id}`,
    faithfulness: d.avg_faithfulness_pct ?? 0,
    aiOk: d.ai_ok_count,
    fallback: d.extractive_fallback_count,
  }));

  const runChartData = metrics.runs.map((r) => ({
    label: `#${r.run_id}`,
    costMilliUsd: Number((r.cost_usd * 1000).toFixed(4)),
    failureRate: r.failure_rate_pct,
  }));

  return (
    <div className="space-y-6">
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Card>
          <p className="text-xs font-medium uppercase tracking-wide text-slate-500">
            Avg Faithfulness
          </p>
          <p className="mt-1 text-2xl font-semibold text-slate-900">
            {metrics.avg_faithfulness_pct != null ? `${metrics.avg_faithfulness_pct}%` : "N/A"}
          </p>
          <p className="mt-0.5 text-xs text-slate-500">Across {metrics.digests.length} digests</p>
        </Card>

        <Card>
          <p className="text-xs font-medium uppercase tracking-wide text-slate-500">
            Tracked LLM Spend
          </p>
          <p className="mt-1 text-2xl font-semibold text-slate-900">
            ${metrics.total_cost_usd.toFixed(5)}
          </p>
          <p className="mt-0.5 text-xs text-slate-500">Across {metrics.total_runs} runs</p>
        </Card>

        <Card>
          <p className="text-xs font-medium uppercase tracking-wide text-slate-500">
            Source Failure Rate
          </p>
          <p className="mt-1 text-2xl font-semibold text-slate-900">
            {metrics.avg_failure_rate_pct}%
          </p>
          <p className="mt-0.5 text-xs text-slate-500">
            {metrics.failing_sources} source(s) currently failing
          </p>
        </Card>

        <Card>
          <p className="text-xs font-medium uppercase tracking-wide text-slate-500">
            Sources Coverage
          </p>
          <p className="mt-1 text-2xl font-semibold text-slate-900">{metrics.total_sources}</p>
          <p className="mt-0.5 text-xs text-slate-500">
            {metrics.rss_sources} RSS · {metrics.web_sources} Web scrape
          </p>
        </Card>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <h3 className="text-sm font-semibold text-slate-900">
            Summary Faithfulness Over Digests (%)
          </h3>
          {digestChartData.length === 0 ? (
            <p className="mt-4 text-sm text-slate-500">
              No non-empty digests yet. Run a digest to see faithfulness scores.
            </p>
          ) : (
            <div className="mt-4 h-56 w-full">
              <ResponsiveContainer width="100%" height={220}>
                <AreaChart data={digestChartData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <XAxis dataKey="label" tick={{ fontSize: 12 }} />
                  <YAxis domain={[0, 100]} tick={{ fontSize: 12 }} />
                  <Tooltip />
                  <Area
                    type="monotone"
                    dataKey="faithfulness"
                    name="Faithfulness %"
                    stroke="#059669"
                    fill="#d1fae5"
                  />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          )}
        </Card>

        <Card>
          <h3 className="text-sm font-semibold text-slate-900">
            LLM Cost Per Run (millidollars · $0.001)
          </h3>
          {runChartData.length === 0 ? (
            <p className="mt-4 text-sm text-slate-500">No pipeline runs recorded yet.</p>
          ) : (
            <div className="mt-4 h-56 w-full">
              <ResponsiveContainer width="100%" height={220}>
                <BarChart data={runChartData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <XAxis dataKey="label" tick={{ fontSize: 12 }} />
                  <YAxis tick={{ fontSize: 12 }} />
                  <Tooltip />
                  <Bar dataKey="costMilliUsd" name="Cost (m$)" fill="#0f172a" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </Card>
      </div>

      <Card>
        <h3 className="text-sm font-semibold text-slate-900">Source Failure Rate Over Runs (%)</h3>
        {runChartData.length === 0 ? (
          <p className="mt-4 text-sm text-slate-500">No source check runs recorded yet.</p>
        ) : (
          <div className="mt-4 h-56 w-full">
            <ResponsiveContainer width="100%" height={220}>
              <LineChart data={runChartData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="label" tick={{ fontSize: 12 }} />
                <YAxis domain={[0, 100]} tick={{ fontSize: 12 }} />
                <Tooltip />
                <Line
                  type="monotone"
                  dataKey="failureRate"
                  name="Failure Rate %"
                  stroke="#dc2626"
                  strokeWidth={2}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        )}
      </Card>
    </div>
  );
}
