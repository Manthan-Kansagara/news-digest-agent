import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { DigestsTab } from "../components/DigestsTab";

describe("DigestsTab", () => {
  it("loads digest items with AI-generated badge and submits thumbs-up feedback", async () => {
    const user = userEvent.setup();
    const getDigestSpy = vi.spyOn(api, "getDigest").mockResolvedValue({
      id: 7,
      period_start: "2026-12-15T00:00:00Z",
      period_end: "2026-12-15T01:00:00Z",
      status: "sent",
      item_count: 1,
      created_at: "2026-12-15T01:00:00Z",
      items: [
        {
          article_id: 99,
          position: 1,
          source_name: "Hacker News",
          title: "Python 3.12 Release",
          url: "https://example.com/py312",
          headline: "Python 3.12 improves error hints",
          bullets: ["Error suggestions are clearer."],
          why_it_matters: "Faster debugging.",
          topics: ["python"],
          importance: 4,
          summary_status: "ok",
          user_rating: null,
        },
      ],
    });
    const fbSpy = vi.spyOn(api, "submitFeedback").mockResolvedValue({ article_id: 99, rating: 1 });

    render(
      <DigestsTab
        digests={[
          {
            id: 7,
            period_start: "2026-12-15T00:00:00Z",
            period_end: "2026-12-15T01:00:00Z",
            status: "sent",
            item_count: 1,
            created_at: "2026-12-15T01:00:00Z",
          },
        ]}
        onRunNow={vi.fn().mockResolvedValue(undefined)}
        running={false}
      />
    );

    expect(await screen.findByText(/python 3\.12 improves error hints/i)).toBeInTheDocument();
    expect(screen.getByText(/ai-generated summary/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /thumbs up/i }));
    await waitFor(() => {
      expect(fbSpy).toHaveBeenCalledWith(99, 1);
    });

    getDigestSpy.mockRestore();
    fbSpy.mockRestore();
  });
});
