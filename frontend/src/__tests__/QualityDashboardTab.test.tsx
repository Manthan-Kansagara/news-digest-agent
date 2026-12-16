import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { QualityDashboardTab } from "../components/QualityDashboardTab";

vi.mock("recharts", async () => {
  const actual = await vi.importActual<typeof import("recharts")>("recharts");
  return {
    ...actual,
    ResponsiveContainer: ({ children }: { children: React.ReactNode }) => (
      <div style={{ width: 600, height: 220 }}>{children}</div>
    ),
  };
});

describe("QualityDashboardTab", () => {
  it("renders summary KPI cards and chart sections", () => {
    render(
      <QualityDashboardTab
        metrics={{
          avg_faithfulness_pct: 94.5,
          total_cost_usd: 0.00215,
          avg_failure_rate_pct: 5.0,
          total_runs: 2,
          total_sources: 3,
          rss_sources: 2,
          web_sources: 1,
          failing_sources: 0,
          runs: [
            {
              run_id: 1,
              started_at: "2026-12-16T02:30:00Z",
              status: "ok",
              cost_usd: 0.001,
              summarized_ok: 4,
              rejected_summaries: 0,
              sources_checked: 2,
              sources_failed: 0,
              failure_rate_pct: 0,
            },
          ],
          digests: [
            {
              digest_id: 1,
              created_at: "2026-12-16T02:31:00Z",
              digest_type: "daily",
              avg_faithfulness_pct: 94.5,
              ai_ok_count: 4,
              extractive_fallback_count: 0,
            },
          ],
        }}
      />
    );

    expect(screen.getByText("94.5%")).toBeInTheDocument();
    expect(screen.getByText("$0.00215")).toBeInTheDocument();
    expect(screen.getByText(/2 RSS · 1 Web scrape/i)).toBeInTheDocument();
    expect(screen.getByText(/summary faithfulness over digests/i)).toBeInTheDocument();
    expect(screen.getByText(/source failure rate over runs/i)).toBeInTheDocument();
  });
});
