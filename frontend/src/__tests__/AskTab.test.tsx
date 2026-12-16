import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { AskTab } from "../components/AskTab";

describe("AskTab", () => {
  it("submits a question and renders grounded citations", async () => {
    const user = userEvent.setup();
    const spy = vi.spyOn(api, "askArchive").mockResolvedValue({
      abstained: false,
      answer: "The RBI kept its benchmark repo rate at 6.25 percent.",
      citations: [
        {
          article_id: 12,
          title: "RBI Holds Repo Rate",
          url: "https://mint.example/rbi",
          source_name: "Mint",
        },
      ],
    });

    render(<AskTab />);
    await user.type(screen.getByLabelText(/archive question/i), "What did RBI decide?");
    await user.click(screen.getByRole("button", { name: /ask archive/i }));

    expect(await screen.findByText(/grounded answer/i)).toBeInTheDocument();
    expect(screen.getByText(/6\.25 percent/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /rbi holds repo rate/i })).toBeInTheDocument();
    spy.mockRestore();
  });
});
