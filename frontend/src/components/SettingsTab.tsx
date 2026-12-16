import { useEffect, useState, type FormEvent } from "react";
import { api, setAccessToken, type UserProfile } from "../api/client";
import { Badge, Button, Card, Input } from "./ui/primitives";

const COMMON_TIMEZONES = [
  "Asia/Kolkata",
  "UTC",
  "America/New_York",
  "America/Los_Angeles",
  "Europe/London",
  "Asia/Singapore",
];

function formatUtcEquivalent(timeHHMM: string, tz: string): string | null {
  const parts = timeHHMM.split(":");
  if (parts.length !== 2) return null;
  const hh = Number(parts[0]);
  const mm = Number(parts[1]);
  if (Number.isNaN(hh) || Number.isNaN(mm)) return null;
  try {
    const now = new Date();
    const utcStr = now.toLocaleString("en-US", { timeZone: "UTC" });
    const tzStr = now.toLocaleString("en-US", { timeZone: tz });
    const offsetMinutes = Math.round(
      (new Date(tzStr).getTime() - new Date(utcStr).getTime()) / 60000
    );
    const utcTotal = (((hh * 60 + mm - offsetMinutes) % 1440) + 1440) % 1440;
    const uh = String(Math.floor(utcTotal / 60)).padStart(2, "0");
    const um = String(utcTotal % 60).padStart(2, "0");
    return `${uh}:${um} UTC`;
  } catch {
    return null;
  }
}

export function SettingsTab({
  profile,
  onUpdated,
  onAccountDeleted,
}: {
  profile: UserProfile;
  onUpdated: (next: UserProfile) => void;
  onAccountDeleted?: () => void;
}) {
  const [timezone, setTimezone] = useState(profile.timezone);
  const [digestTime, setDigestTime] = useState(profile.digest_time);
  const [dailyLookbackHours, setDailyLookbackHours] = useState<number>(
    profile.daily_lookback_hours ?? 0
  );
  const [autoScheduleEnabled, setAutoScheduleEnabled] = useState(
    profile.auto_schedule_enabled ?? true
  );
  const [summaryStyle, setSummaryStyle] = useState<"concise" | "detailed">(profile.summary_style);
  const [maxItems, setMaxItems] = useState(profile.max_items);
  const [emailEnabled, setEmailEnabled] = useState(profile.email_enabled);
  const [telegramEnabled, setTelegramEnabled] = useState(profile.telegram_enabled);
  const [requireApproval, setRequireApproval] = useState(Boolean(profile.require_digest_approval));
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  // Account management states
  const [accountEmail, setAccountEmail] = useState(profile.email);
  const [accountMsg, setAccountMsg] = useState<string | null>(null);
  const [accountErr, setAccountErr] = useState<string | null>(null);
  const [accountSaving, setAccountSaving] = useState(false);

  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [pwMsg, setPwMsg] = useState<string | null>(null);
  const [pwErr, setPwErr] = useState<string | null>(null);
  const [pwSaving, setPwSaving] = useState(false);

  const [deletePassword, setDeletePassword] = useState("");
  const [deleteErr, setDeleteErr] = useState<string | null>(null);
  const [deleting, setDeleting] = useState(false);

  useEffect(() => {
    setTimezone(profile.timezone);
    setDigestTime(profile.digest_time);
    setDailyLookbackHours(profile.daily_lookback_hours ?? 0);
    setAutoScheduleEnabled(profile.auto_schedule_enabled ?? true);
    setSummaryStyle(profile.summary_style);
    setMaxItems(profile.max_items);
    setEmailEnabled(profile.email_enabled);
    setTelegramEnabled(profile.telegram_enabled);
    setRequireApproval(Boolean(profile.require_digest_approval));
    setAccountEmail(profile.email);
  }, [profile]);

  async function handleSave(e: FormEvent) {
    e.preventDefault();
    setMessage(null);
    setError(null);
    setSaving(true);
    try {
      const updated = await api.updateSettings({
        timezone,
        digest_time: digestTime,
        daily_lookback_hours: dailyLookbackHours,
        auto_schedule_enabled: autoScheduleEnabled,
        summary_style: summaryStyle,
        max_items: maxItems,
        email_enabled: emailEnabled,
        telegram_enabled: telegramEnabled,
        require_digest_approval: requireApproval,
      });
      onUpdated(updated);
      setMessage("Settings saved.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update settings");
    } finally {
      setSaving(false);
    }
  }

  async function handleUpdateEmail(e: FormEvent) {
    e.preventDefault();
    setAccountMsg(null);
    setAccountErr(null);
    setAccountSaving(true);
    try {
      const updated = await api.updateAccountEmail(accountEmail);
      onUpdated(updated);
      setAccountMsg("Account email updated.");
    } catch (err) {
      setAccountErr(err instanceof Error ? err.message : "Could not update email");
    } finally {
      setAccountSaving(false);
    }
  }

  async function handleChangePassword(e: FormEvent) {
    e.preventDefault();
    setPwMsg(null);
    setPwErr(null);
    setPwSaving(true);
    try {
      await api.changePassword(currentPassword, newPassword);
      setCurrentPassword("");
      setNewPassword("");
      setPwMsg("Password updated.");
    } catch (err) {
      setPwErr(err instanceof Error ? err.message : "Could not change password");
    } finally {
      setPwSaving(false);
    }
  }

  async function handleDeleteAccount(e: FormEvent) {
    e.preventDefault();
    setDeleteErr(null);
    setDeleting(true);
    try {
      await api.deleteAccount(deletePassword);
      setAccessToken(null);
      if (onAccountDeleted) onAccountDeleted();
    } catch (err) {
      setDeleteErr(err instanceof Error ? err.message : "Could not delete account");
    } finally {
      setDeleting(false);
    }
  }

  const utcHint = formatUtcEquivalent(digestTime, timezone);

  return (
    <div className="space-y-6">
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold">Daily Timing, Feed Duration & Delivery</h2>
            <p className="mt-0.5 text-xs text-slate-500">
              {autoScheduleEnabled
                ? `Automated daily run active for ${digestTime} (${timezone})${utcHint ? ` · ${utcHint}` : ""}.`
                : "Automated daily schedule is paused for this account."}
              {profile.last_scheduled_digest_date
                ? ` Last scheduled run: ${profile.last_scheduled_digest_date}.`
                : ""}
            </p>
          </div>
          <Badge tone={autoScheduleEnabled ? "green" : "amber"}>
            {autoScheduleEnabled ? "Schedule Active" : "Schedule Paused"}
          </Badge>
        </div>

        <form onSubmit={handleSave} className="mt-4 grid gap-4 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700" htmlFor="tz">
              Timezone
            </label>
            <Input
              id="tz"
              list="common-timezones"
              value={timezone}
              onChange={(e) => setTimezone(e.target.value)}
            />
            <datalist id="common-timezones">
              {COMMON_TIMEZONES.map((z) => (
                <option key={z} value={z} />
              ))}
            </datalist>
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700" htmlFor="dtime">
              Daily Digest Time (24h)
            </label>
            <Input
              id="dtime"
              type="time"
              value={digestTime}
              onChange={(e) => setDigestTime(e.target.value)}
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700" htmlFor="duration">
              Daily News Feed Duration
            </label>
            <select
              id="duration"
              value={dailyLookbackHours}
              onChange={(e) => setDailyLookbackHours(Number(e.target.value))}
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
            >
              <option value={24}>Last 24 hours</option>
              <option value={48}>Last 2 days (48h)</option>
              <option value={168}>Last 1 week (7 days)</option>
              <option value={720}>Last 1 month (30 days)</option>
              <option value={0}>All unsent backlog (no cutoff)</option>
            </select>
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700" htmlFor="max-items">
              Max Items per Digest
            </label>
            <Input
              id="max-items"
              type="number"
              min={1}
              max={50}
              value={maxItems}
              onChange={(e) => setMaxItems(Number(e.target.value))}
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700" htmlFor="style">
              Summary Style
            </label>
            <select
              id="style"
              value={summaryStyle}
              onChange={(e) => setSummaryStyle(e.target.value as "concise" | "detailed")}
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
            >
              <option value="concise">Concise</option>
              <option value="detailed">Detailed</option>
            </select>
          </div>

          <div className="flex flex-col justify-end gap-2">
            <label className="flex items-center gap-2 text-sm text-slate-800">
              <input
                type="checkbox"
                checked={autoScheduleEnabled}
                onChange={(e) => setAutoScheduleEnabled(e.target.checked)}
              />
              Enable automated daily schedule
            </label>
            <label className="flex items-center gap-2 text-sm text-slate-800">
              <input
                type="checkbox"
                checked={requireApproval}
                onChange={(e) => setRequireApproval(e.target.checked)}
              />
              Require manual approval before sending (HITL)
            </label>
          </div>

          <label className="flex items-center gap-2 text-sm text-slate-800">
            <input
              type="checkbox"
              checked={emailEnabled}
              onChange={(e) => setEmailEnabled(e.target.checked)}
            />
            Email delivery ({profile.email})
          </label>

          <label className="flex items-center gap-2 text-sm text-slate-800">
            <input
              type="checkbox"
              checked={telegramEnabled}
              disabled={!profile.telegram_linked}
              onChange={(e) => setTelegramEnabled(e.target.checked)}
            />
            Telegram delivery {profile.telegram_linked ? "(linked)" : "(link below first)"}
          </label>

          <div className="sm:col-span-2">
            {message && (
              <p className="mb-3 rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-700">
                {message}
              </p>
            )}
            {error && (
              <p role="alert" className="mb-3 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">
                {error}
              </p>
            )}
            <Button type="submit" disabled={saving}>
              {saving ? "Saving..." : "Save Settings"}
            </Button>
          </div>
        </form>
      </Card>

      <Card>
        <h3 className="text-base font-semibold">Account Management</h3>
        <div className="mt-4 grid gap-6 md:grid-cols-2">
          <form onSubmit={handleUpdateEmail} className="space-y-3">
            <label className="block text-xs font-medium text-slate-700" htmlFor="acct-email">
              Account & Delivery Email
            </label>
            <Input
              id="acct-email"
              type="email"
              required
              value={accountEmail}
              onChange={(e) => setAccountEmail(e.target.value)}
            />
            {accountMsg && (
              <p className="rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-700">
                {accountMsg}
              </p>
            )}
            {accountErr && (
              <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">
                {accountErr}
              </p>
            )}
            <Button type="submit" variant="secondary" disabled={accountSaving}>
              {accountSaving ? "Updating..." : "Update Email"}
            </Button>
          </form>

          <form onSubmit={handleChangePassword} className="space-y-3">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700" htmlFor="cur-pw">
                Current Password
              </label>
              <Input
                id="cur-pw"
                type="password"
                required
                value={currentPassword}
                onChange={(e) => setCurrentPassword(e.target.value)}
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700" htmlFor="new-pw">
                New Password (min 8 chars)
              </label>
              <Input
                id="new-pw"
                type="password"
                required
                minLength={8}
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
              />
            </div>
            {pwMsg && (
              <p className="rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-700">
                {pwMsg}
              </p>
            )}
            {pwErr && (
              <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">
                {pwErr}
              </p>
            )}
            <Button type="submit" variant="secondary" disabled={pwSaving}>
              {pwSaving ? "Changing..." : "Change Password"}
            </Button>
          </form>
        </div>

        <form
          onSubmit={handleDeleteAccount}
          className="mt-6 flex flex-wrap items-end gap-3 border-t border-slate-200 pt-4"
        >
          <div className="min-w-[220px] flex-1">
            <label className="mb-1 block text-xs font-medium text-red-700" htmlFor="del-pw">
              Delete Account Permanently (enter password to confirm)
            </label>
            <Input
              id="del-pw"
              type="password"
              required
              value={deletePassword}
              onChange={(e) => setDeletePassword(e.target.value)}
              placeholder="Confirm current password"
            />
          </div>
          <Button type="submit" variant="danger" disabled={deleting}>
            {deleting ? "Deleting..." : "Delete Account"}
          </Button>
          {deleteErr && (
            <p role="alert" className="w-full rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">
              {deleteErr}
            </p>
          )}
        </form>
      </Card>

      <Card>
        <div className="flex items-center gap-2">
          <h3 className="text-base font-semibold">Telegram Bot Setup</h3>
          <Badge tone={profile.telegram_linked ? "green" : "amber"}>
            {profile.telegram_linked ? "Linked" : "Not linked"}
          </Badge>
        </div>
        <p className="mt-1 text-sm text-slate-600">
          Open your Telegram bot and send this personal command to link your chat:
        </p>
        <pre className="mt-3 overflow-x-auto rounded-lg bg-slate-900 px-3.5 py-2.5 text-sm text-slate-100">
          /start {profile.telegram_link_token ?? "<refresh-to-generate>"}
        </pre>
      </Card>

      {profile.topic_weights && Object.keys(profile.topic_weights).length > 0 && (
        <Card>
          <h3 className="text-base font-semibold">Learned Topic Preferences</h3>
          <p className="mt-1 text-sm text-slate-600">
            Updated automatically from your 👍 / 👎 ratings to rank future digests.
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            {Object.entries(profile.topic_weights).map(([topic, weight]) => (
              <Badge key={topic} tone={weight > 0 ? "green" : "red"}>
                {topic}: {weight > 0 ? `+${weight}` : weight}
              </Badge>
            ))}
          </div>
        </Card>
      )}
    </div>
  );
}
