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
import { useTheme } from "../lib/theme";
import { Card } from "./ui/primitives";

export function QualityDashboardTab({ metrics }: { metrics: QualityDashboardResponse | null }) {
  const { isDark } = useTheme();

  if (!metrics) {
    return (
      <Card>
        <p className="text-sm text-stone-500 dark:text-zinc-400">Loading quality telemetry...</p>
      </Card>
    );
  }

  const gridStroke = isDark ? "rgba(255,255,255,0.07)" : "rgba(28,25,23,0.08)";
  const axisStroke = isDark ? "#71717a" : "#78716c";
  const tickColor = isDark ? "#a1a1aa" : "#57534e";
  const tooltipStyle = isDark
    ? {
        backgroundColor: "#0e121b",
        borderColor: "rgba(255,255,255,0.14)",
        borderRadius: "12px",
        color: "#f4f4f5",
        fontSize: "12px",
      }
    : {
        backgroundColor: "#ffffff",
        borderColor: "#d6d3d1",
        borderRadius: "12px",
        color: "#1c1917",
        fontSize: "12px",
      };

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
        <Card className="relative overflow-hidden">
          <div className="pointer-events-none absolute inset-x-0 top-0 h-0.5 bg-emerald-600 dark:bg-emerald-400/70" />
          <p className="font-mono text-[10px] font-medium uppercase tracking-widest text-stone-500 dark:text-zinc-400">
            Avg Faithfulness
          </p>
          <p className="mt-2 font-mono text-3xl font-semibold text-emerald-700 dark:text-emerald-300">
            {metrics.avg_faithfulness_pct != null ? `${metrics.avg_faithfulness_pct}%` : "N/A"}
          </p>
          <p className="mt-1 text-xs text-stone-500 dark:text-zinc-500">
            Across {metrics.digests.length} digests
          </p>
        </Card>

        <Card className="relative overflow-hidden">
          <div className="pointer-events-none absolute inset-x-0 top-0 h-0.5 bg-amber-600 dark:bg-amber-400/70" />
          <p className="font-mono text-[10px] font-medium uppercase tracking-widest text-stone-500 dark:text-zinc-400">
            Tracked LLM Spend
          </p>
          <p className="mt-2 font-mono text-3xl font-semibold text-amber-700 dark:text-amber-300">
            ${metrics.total_cost_usd.toFixed(5)}
          </p>
          <p className="mt-1 text-xs text-stone-500 dark:text-zinc-500">
            Across {metrics.total_runs} runs
          </p>
        </Card>

        <Card className="relative overflow-hidden">
          <div className="pointer-events-none absolute inset-x-0 top-0 h-0.5 bg-rose-600 dark:bg-rose-400/70" />
          <p className="font-mono text-[10px] font-medium uppercase tracking-widest text-stone-500 dark:text-zinc-400">
            Source Failure Rate
          </p>
          <p className="mt-2 font-mono text-3xl font-semibold text-rose-700 dark:text-rose-300">
            {metrics.avg_failure_rate_pct}%
          </p>
          <p className="mt-1 text-xs text-stone-500 dark:text-zinc-500">
            {metrics.failing_sources} source(s) currently failing
          </p>
        </Card>

        <Card className="relative overflow-hidden">
          <div className="pointer-events-none absolute inset-x-0 top-0 h-0.5 bg-sky-600 dark:bg-sky-400/70" />
          <p className="font-mono text-[10px] font-medium uppercase tracking-widest text-stone-500 dark:text-zinc-400">
            Sources Coverage
          </p>
          <p className="mt-2 font-mono text-3xl font-semibold text-stone-900 dark:text-zinc-100">
            {metrics.total_sources}
          </p>
          <p className="mt-1 text-xs text-stone-600 dark:text-zinc-400">
            {metrics.rss_sources} RSS · {metrics.web_sources} Web scrape
          </p>
        </Card>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <h3 className="font-serif text-xl text-stone-900 dark:text-zinc-50">
            Summary Faithfulness Over Digests (%)
          </h3>
          {digestChartData.length === 0 ? (
            <p className="mt-4 text-sm text-stone-500 dark:text-zinc-400">
              No non-empty digests yet. Run a digest to see faithfulness scores.
            </p>
          ) : (
            <div className="mt-4 h-56 w-full">
              <ResponsiveContainer width="100%" height={220}>
                <AreaChart data={digestChartData}>
                  <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
                  <XAxis dataKey="label" stroke={axisStroke} tick={{ fontSize: 12, fill: tickColor }} />
                  <YAxis domain={[0, 100]} stroke={axisStroke} tick={{ fontSize: 12, fill: tickColor }} />
                  <Tooltip contentStyle={tooltipStyle} />
                  <Area
                    type="monotone"
                    dataKey="faithfulness"
                    name="Accuracy %"
                    stroke={isDark ? "#34d399" : "#047857"}
                    strokeWidth={2}
                    fill={isDark ? "rgba(52, 211, 153, 0.16)" : "rgba(4, 120, 87, 0.14)"}
                  />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          )}
        </Card>

        <Card>
          <h3 className="font-serif text-xl text-stone-900 dark:text-zinc-50">
            Cost Per Briefing Run ($0.001 units)
          </h3>
          {runChartData.length === 0 ? (
            <p className="mt-4 text-sm text-stone-500 dark:text-zinc-400">
              No pipeline runs recorded yet.
            </p>
          ) : (
            <div className="mt-4 h-56 w-full">
              <ResponsiveContainer width="100%" height={220}>
                <BarChart data={runChartData}>
                  <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
                  <XAxis dataKey="label" stroke={axisStroke} tick={{ fontSize: 12, fill: tickColor }} />
                  <YAxis stroke={axisStroke} tick={{ fontSize: 12, fill: tickColor }} />
                  <Tooltip contentStyle={tooltipStyle} />
                  <Bar
                    dataKey="costMilliUsd"
                    name="Cost ($0.001)"
                    fill={isDark ? "#f59e0b" : "#d97706"}
                    radius={[6, 6, 0, 0]}
                  />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </Card>
      </div>

      <Card>
        <h3 className="font-serif text-xl text-stone-900 dark:text-zinc-50">
          Source Failure Rate Over Runs (%)
        </h3>
        {runChartData.length === 0 ? (
          <p className="mt-4 text-sm text-stone-500 dark:text-zinc-400">
            No source check runs recorded yet.
          </p>
        ) : (
          <div className="mt-4 h-56 w-full">
            <ResponsiveContainer width="100%" height={220}>
              <LineChart data={runChartData}>
                <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
                <XAxis dataKey="label" stroke={axisStroke} tick={{ fontSize: 12, fill: tickColor }} />
                <YAxis domain={[0, 100]} stroke={axisStroke} tick={{ fontSize: 12, fill: tickColor }} />
                <Tooltip contentStyle={tooltipStyle} />
                <Line
                  type="monotone"
                  dataKey="failureRate"
                  name="Failure Rate %"
                  stroke={isDark ? "#fb7185" : "#e11d48"}
                  strokeWidth={2.5}
                  dot={{ r: 3, fill: isDark ? "#fb7185" : "#e11d48" }}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        )}
      </Card>
    </div>
  );
}
