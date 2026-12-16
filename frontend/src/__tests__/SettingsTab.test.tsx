import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { api, type UserProfile } from "../api/client";
import { SettingsTab } from "../components/SettingsTab";

const baseProfile: UserProfile = {
  id: 1,
  email: "user@example.com",
  timezone: "Asia/Kolkata",
  digest_time: "06:00",
  summary_style: "concise",
  max_items: 15,
  email_enabled: true,
  telegram_enabled: false,
  require_digest_approval: false,
  daily_lookback_hours: 24,
  auto_schedule_enabled: true,
  telegram_linked: false,
  telegram_link_token: "tok-1",
};

describe("SettingsTab", () => {
  it("saves feed duration + daily time and updates account email", async () => {
    const user = userEvent.setup();
    const onUpdated = vi.fn();
    const updateSettingsSpy = vi.spyOn(api, "updateSettings").mockResolvedValue({
      ...baseProfile,
      digest_time: "08:00",
      daily_lookback_hours: 48,
    });
    const updateEmailSpy = vi.spyOn(api, "updateAccountEmail").mockResolvedValue({
      ...baseProfile,
      email: "newmail@example.com",
    });

    render(<SettingsTab profile={baseProfile} onUpdated={onUpdated} />);

    await user.selectOptions(screen.getByLabelText(/daily news feed duration/i), "48");
    const timeInput = screen.getByLabelText(/daily digest time/i);
    await user.clear(timeInput);
    await user.type(timeInput, "08:00");
    const extraInput = screen.getByLabelText(/additional email recipients/i);
    await user.type(extraInput, "a@example.com, b@example.com");

    await user.click(screen.getByRole("button", { name: /save settings/i }));

    await waitFor(() => {
      expect(updateSettingsSpy).toHaveBeenCalledWith(
        expect.objectContaining({
          digest_time: "08:00",
          daily_lookback_hours: 48,
          extra_email_recipients: ["a@example.com", "b@example.com"],
        })
      );
    });

    const emailInput = screen.getByLabelText(/account & delivery email/i);
    await user.clear(emailInput);
    await user.type(emailInput, "newmail@example.com");
    await user.click(screen.getByRole("button", { name: /update email/i }));

    await waitFor(() => {
      expect(updateEmailSpy).toHaveBeenCalledWith("newmail@example.com");
      expect(onUpdated).toHaveBeenCalled();
    });
  });
});
