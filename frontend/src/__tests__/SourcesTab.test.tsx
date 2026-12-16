import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { api, type SourceItem } from "../api/client";
import { SourcesTab } from "../components/SourcesTab";

describe("SourcesTab", () => {
  it("previews a feed and confirms adding it", async () => {
    const user = userEvent.setup();
    const previewSpy = vi.spyOn(api, "previewSource").mockResolvedValue({
      site_url: "https://simonwillison.net",
      feed_url: "https://simonwillison.net/atom/everything/",
      feed_title: "Simon Willison's Weblog",
      latest_titles: ["Post 1", "Post 2", "Post 3"],
    });
    const createSpy = vi.spyOn(api, "createSource").mockResolvedValue({
      id: 1,
      name: "Simon Willison's Weblog",
      site_url: "https://simonwillison.net",
      feed_url: "https://simonwillison.net/atom/everything/",
      type: "rss",
      status: "active",
      consecutive_failures: 0,
      last_checked_at: null,
      next_retry_at: null,
    });
    const onReload = vi.fn().mockResolvedValue(undefined);

    render(<SourcesTab sources={[]} onReload={onReload} />);

    await user.type(screen.getByLabelText(/website or feed url/i), "https://simonwillison.net");
    await user.click(screen.getByRole("button", { name: /preview feed/i }));

    expect(await screen.findByText(/post 1/i)).toBeInTheDocument();
    expect(previewSpy).toHaveBeenCalledWith("https://simonwillison.net");

    await user.click(screen.getByRole("button", { name: /confirm & add/i }));
    await waitFor(() => {
      expect(createSpy).toHaveBeenCalledWith({
        name: "Simon Willison's Weblog",
        feed_url: "https://simonwillison.net/atom/everything/",
        site_url: "https://simonwillison.net",
      });
      expect(onReload).toHaveBeenCalled();
    });

    previewSpy.mockRestore();
    createSpy.mockRestore();
  });

  it("toggles pause on an active source", async () => {
    const user = userEvent.setup();
    const sample: SourceItem = {
      id: 42,
      name: "Hacker News",
      site_url: "https://news.ycombinator.com",
      feed_url: "https://news.ycombinator.com/rss",
      type: "rss",
      status: "active",
      consecutive_failures: 0,
      last_checked_at: null,
      next_retry_at: null,
    };
    const updateSpy = vi.spyOn(api, "updateSource").mockResolvedValue({ ...sample, status: "paused" });
    const onReload = vi.fn().mockResolvedValue(undefined);

    render(<SourcesTab sources={[sample]} onReload={onReload} />);
    await user.click(screen.getByRole("button", { name: /pause hacker news/i }));

    await waitFor(() => {
      expect(updateSpy).toHaveBeenCalledWith(42, { status: "paused" });
      expect(onReload).toHaveBeenCalled();
    });
    updateSpy.mockRestore();
  });
});
