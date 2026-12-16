export interface UserProfile {
  id: number;
  email: string;
  timezone: string;
  digest_time: string;
  summary_style: "concise" | "detailed";
  max_items: number;
  email_enabled: boolean;
  telegram_enabled: boolean;
  require_digest_approval?: boolean;
  daily_lookback_hours?: number | null;
  auto_schedule_enabled?: boolean;
  last_scheduled_digest_date?: string | null;
  extra_email_recipients?: string[];
  topic_weights?: Record<string, number>;
  telegram_linked: boolean;
  telegram_link_token: string | null;
}

export interface AuthResponse {
  access_token: string;
  token_type: string;
  user: UserProfile;
}

export interface SourcePreview {
  site_url: string;
  feed_url: string;
  feed_title: string;
  latest_titles: string[];
  source_type?: "rss" | "web";
  scrape_selector?: string | null;
}

export interface SourceItem {
  id: number;
  name: string;
  site_url: string | null;
  feed_url: string;
  type: string;
  scrape_selector?: string | null;
  status: string;
  consecutive_failures: number;
  last_checked_at: string | null;
  next_retry_at: string | null;
}

export interface DigestSummary {
  id: number;
  period_start: string;
  period_end: string;
  digest_type?: string;
  status: string;
  item_count: number;
  created_at: string;
}

export interface DigestItem {
  article_id: number;
  position: number;
  source_name: string;
  title: string;
  url: string;
  headline: string;
  bullets: string[];
  why_it_matters: string;
  topics: string[];
  importance: number;
  summary_status: string;
  faithfulness_score?: number | null;
  also_covered_by?: string[];
  cluster_id?: number | null;
  why_this_item?: string;
  user_rating: number | null;
}

export interface AskCitation {
  article_id: number;
  title: string;
  url: string;
  source_name: string;
}

export interface AskResponse {
  abstained: boolean;
  answer: string;
  citations: AskCitation[];
}

export interface DigestDetail extends DigestSummary {
  items: DigestItem[];
}

export interface JobRunItem {
  id: number;
  user_id: number | null;
  started_at: string;
  finished_at: string | null;
  status: string;
  stats: Record<string, unknown>;
}

export interface QualityRunPoint {
  run_id: number;
  started_at: string;
  status: string;
  cost_usd: number;
  summarized_ok: number;
  rejected_summaries: number;
  sources_checked: number;
  sources_failed: number;
  failure_rate_pct: number;
}

export interface QualityDigestPoint {
  digest_id: number;
  created_at: string;
  digest_type: string;
  avg_faithfulness_pct: number | null;
  ai_ok_count: number;
  extractive_fallback_count: number;
}

export interface QualityDashboardResponse {
  avg_faithfulness_pct: number | null;
  total_cost_usd: number;
  avg_failure_rate_pct: number;
  total_runs: number;
  total_sources: number;
  rss_sources: number;
  web_sources: number;
  failing_sources: number;
  runs: QualityRunPoint[];
  digests: QualityDigestPoint[];
}

const API_BASE = import.meta.env.VITE_API_BASE || "/api";

let accessToken: string | null = null;
let inflightRefresh: Promise<AuthResponse | null> | null = null;

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

async function rawRequest<T>(path: string, init: RequestInit = {}, retry = true): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (accessToken) {
    headers.set("Authorization", `Bearer ${accessToken}`);
  }

  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers,
    credentials: "include",
  });

  if (res.status === 401 && retry && !path.startsWith("/auth/")) {
    const refreshed = await tryRefreshSession();
    if (refreshed) {
      return rawRequest<T>(path, init, false);
    }
  }

  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    try {
      const errBody = (await res.json()) as {
        detail?: string | Array<{ msg?: string; loc?: Array<string | number> }>;
      };
      if (typeof errBody.detail === "string") {
        message = errBody.detail;
      } else if (Array.isArray(errBody.detail) && errBody.detail.length > 0) {
        message = errBody.detail
          .map((item) => {
            const field = item.loc ? item.loc.slice(1).join(".") : "";
            return field ? `${field}: ${item.msg ?? "Invalid value"}` : (item.msg ?? "Invalid value");
          })
          .join("; ");
      }
    } catch {
      // keep status fallback
    }
    throw new Error(message);
  }

  if (res.status === 204) {
    return undefined as T;
  }
  return (await res.json()) as T;
}

export async function tryRefreshSession(): Promise<AuthResponse | null> {
  if (inflightRefresh) {
    return inflightRefresh;
  }
  inflightRefresh = (async () => {
    try {
      const res = await fetch(`${API_BASE}/auth/refresh`, {
        method: "POST",
        credentials: "include",
      });
      if (!res.ok) {
        setAccessToken(null);
        return null;
      }
      const data = (await res.json()) as AuthResponse;
      setAccessToken(data.access_token);
      return data;
    } catch {
      return null;
    } finally {
      inflightRefresh = null;
    }
  })();
  return inflightRefresh;
}

export const api = {
  register: async (email: string, password: string): Promise<AuthResponse> => {
    const data = await rawRequest<AuthResponse>("/auth/register", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
    setAccessToken(data.access_token);
    return data;
  },
  login: async (email: string, password: string): Promise<AuthResponse> => {
    const data = await rawRequest<AuthResponse>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
    setAccessToken(data.access_token);
    return data;
  },
  logout: async (): Promise<void> => {
    await rawRequest<void>("/auth/logout", { method: "POST" }, false);
    setAccessToken(null);
  },
  listSources: () => rawRequest<SourceItem[]>("/sources"),
  previewSource: (url: string, scrape_selector?: string | null) =>
    rawRequest<SourcePreview>("/sources/preview", {
      method: "POST",
      body: JSON.stringify({
        url,
        ...(scrape_selector && scrape_selector.trim()
          ? { scrape_selector: scrape_selector.trim() }
          : {}),
      }),
    }),
  createSource: (payload: {
    name: string;
    feed_url: string;
    site_url?: string | null;
    source_type?: "rss" | "web";
    scrape_selector?: string | null;
  }) =>
    rawRequest<SourceItem>("/sources", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateSource: (id: number, payload: { name?: string; status?: "active" | "paused" }) =>
    rawRequest<SourceItem>(`/sources/${id}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  deleteSource: (id: number) => rawRequest<void>(`/sources/${id}`, { method: "DELETE" }),
  approveSource: (id: number) =>
    rawRequest<{ kind: string; target_id: number; status: string }>(`/sources/${id}/approve`, {
      method: "POST",
    }),
  rejectSource: (id: number) =>
    rawRequest<{ kind: string; target_id: number; status: string }>(`/sources/${id}/reject`, {
      method: "POST",
    }),
  listDigests: () => rawRequest<DigestSummary[]>("/digests"),
  getDigest: (id: number) => rawRequest<DigestDetail>(`/digests/${id}`),
  runDigestNow: (lookbackHours?: number | null) =>
    rawRequest<{ status: string; stats: Record<string, unknown> }>("/digests/run-now", {
      method: "POST",
      body: lookbackHours != null ? JSON.stringify({ lookback_hours: lookbackHours }) : undefined,
    }),
  generateRollupDigest: (lookbackDays: number) =>
    rawRequest<DigestSummary>("/digests/rollup", {
      method: "POST",
      body: JSON.stringify({ lookback_days: lookbackDays }),
    }),
  generateWeeklyDigest: () =>
    rawRequest<DigestSummary>("/digests/weekly", {
      method: "POST",
    }),
  approveDigest: (id: number) =>
    rawRequest<{ kind: string; target_id: number; status: string }>(`/digests/${id}/approve`, {
      method: "POST",
    }),
  rejectDigest: (id: number) =>
    rawRequest<{ kind: string; target_id: number; status: string }>(`/digests/${id}/reject`, {
      method: "POST",
    }),
  askArchive: (question: string) =>
    rawRequest<AskResponse>("/ask", {
      method: "POST",
      body: JSON.stringify({ question }),
    }),
  getSettings: () => rawRequest<UserProfile>("/settings"),
  updateSettings: (payload: Partial<UserProfile>) =>
    rawRequest<UserProfile>("/settings", {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  updateAccountEmail: (email: string) =>
    rawRequest<UserProfile>("/auth/account", {
      method: "PATCH",
      body: JSON.stringify({ email }),
    }),
  changePassword: (current_password: string, new_password: string) =>
    rawRequest<void>("/auth/change-password", {
      method: "POST",
      body: JSON.stringify({ current_password, new_password }),
    }),
  deleteAccount: (password: string) =>
    rawRequest<void>("/auth/account", {
      method: "DELETE",
      body: JSON.stringify({ password }),
    }),
  submitFeedback: (article_id: number, rating: 1 | -1) =>
    rawRequest<{ article_id: number; rating: number }>("/feedback", {
      method: "POST",
      body: JSON.stringify({ article_id, rating }),
    }),
  listJobRuns: () => rawRequest<JobRunItem[]>("/job-runs"),
  getQualityMetrics: () => rawRequest<QualityDashboardResponse>("/quality-metrics"),
};
