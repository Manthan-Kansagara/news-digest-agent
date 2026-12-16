import { useState, type FormEvent } from "react";
import { Newspaper, ShieldCheck, Sparkles, Zap } from "lucide-react";
import { api, type UserProfile } from "../api/client";
import { ThemeToggleButton } from "../lib/theme";
import { Badge, Button, Card, Input } from "./ui/primitives";

export function AuthForm({ onSuccess }: { onSuccess: (user: UserProfile) => void }) {
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const res =
        mode === "register" ? await api.register(email, password) : await api.login(email, password);
      onSuccess(res.user);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="mx-auto flex min-h-screen max-w-6xl flex-col justify-center px-4 py-8 sm:px-6">
      <div className="mb-6 flex justify-end">
        <ThemeToggleButton />
      </div>

      <div className="grid w-full items-center gap-10 lg:grid-cols-12">
        <div className="space-y-6 lg:col-span-7">
          <div className="inline-flex items-center gap-2 rounded-full border border-amber-300 bg-amber-50 px-3.5 py-1 text-xs font-semibold tracking-wider text-amber-900 uppercase dark:border-amber-400/25 dark:bg-amber-400/10 dark:text-amber-300">
            <span className="h-1.5 w-1.5 rounded-full bg-amber-600 animate-pulse dark:bg-amber-400" />
            Your Personal Morning Briefing
          </div>

          <h1 className="font-serif text-5xl leading-[1.04] tracking-tight text-stone-900 sm:text-6xl dark:text-zinc-50">
            News Digest Agent
            <span className="block text-amber-700 italic dark:text-amber-300/95">
              read less, stay ahead.
            </span>
          </h1>

          <p className="max-w-xl text-base leading-relaxed text-stone-600 dark:text-zinc-400">
            Pick the news websites, blogs, and publications you trust. Every day at your chosen
            time, we gather what is new, merge duplicate stories, and send one clean, accurate
            summary straight to your inbox and Telegram.
          </p>

          <div className="grid gap-3 pt-2 sm:grid-cols-3">
            <div className="rounded-xl border border-stone-200 bg-white/80 p-3.5 shadow-sm dark:border-white/10 dark:bg-white/[0.03] dark:shadow-none">
              <ShieldCheck className="h-4 w-4 text-emerald-700 dark:text-emerald-400" />
              <p className="mt-2 text-xs font-semibold text-stone-900 dark:text-zinc-100">
                Fact-Checked Summaries
              </p>
              <p className="mt-0.5 text-xs text-stone-600 dark:text-zinc-400">
                Every takeaway is checked against the original article with direct source links.
              </p>
            </div>
            <div className="rounded-xl border border-stone-200 bg-white/80 p-3.5 shadow-sm dark:border-white/10 dark:bg-white/[0.03] dark:shadow-none">
              <Sparkles className="h-4 w-4 text-amber-700 dark:text-amber-400" />
              <p className="mt-2 text-xs font-semibold text-stone-900 dark:text-zinc-100">
                Your Time & Duration
              </p>
              <p className="mt-0.5 text-xs text-stone-600 dark:text-zinc-400">
                Wake up to daily morning updates, or catch up across 2 days, 1 week, or 1 month.
              </p>
            </div>
            <div className="rounded-xl border border-stone-200 bg-white/80 p-3.5 shadow-sm dark:border-white/10 dark:bg-white/[0.03] dark:shadow-none">
              <Zap className="h-4 w-4 text-orange-700 dark:text-orange-400" />
              <p className="mt-2 text-xs font-semibold text-stone-900 dark:text-zinc-100">
                Ask, Telegram & Share
              </p>
              <p className="mt-0.5 text-xs text-stone-600 dark:text-zinc-400">
                Ask questions over past news, manage feeds in Telegram, or email a group together.
              </p>
            </div>
          </div>
        </div>

        <div className="lg:col-span-5">
          <Card className="relative overflow-hidden border-stone-200 bg-white p-7 dark:border-white/15 dark:bg-[#121723]/95">
            <div className="pointer-events-none absolute inset-x-0 top-0 h-px bg-gradient-to-r from-transparent via-amber-500/70 to-transparent" />
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <span className="flex h-9 w-9 items-center justify-center rounded-xl border border-amber-300 bg-amber-50 text-amber-800 dark:border-amber-400/30 dark:bg-amber-400/15 dark:text-amber-300">
                  <Newspaper className="h-4 w-4" />
                </span>
                <div>
                  <h2 className="text-lg font-semibold text-stone-900 dark:text-zinc-100">
                    {mode === "login" ? "Newsroom Sign In" : "Create Desk Account"}
                  </h2>
                  <p className="text-xs text-stone-500 dark:text-zinc-400">
                    {mode === "login"
                      ? "Sign in to manage your sources and digests."
                      : "Create an account to start building your personal digest."}
                  </p>
                </div>
              </div>
              <Badge tone="amber">{mode === "login" ? "Private" : "New"}</Badge>
            </div>

            <form onSubmit={handleSubmit} className="mt-6 space-y-4">
              <div>
                <label
                  className="mb-1.5 block text-xs font-medium text-stone-700 dark:text-zinc-300"
                  htmlFor="email"
                >
                  Email
                </label>
                <Input
                  id="email"
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="you@example.com"
                />
              </div>
              <div>
                <label
                  className="mb-1.5 block text-xs font-medium text-stone-700 dark:text-zinc-300"
                  htmlFor="password"
                >
                  Password
                </label>
                <Input
                  id="password"
                  type="password"
                  required
                  minLength={8}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="At least 8 characters"
                />
              </div>

              {error && (
                <p
                  role="alert"
                  className="rounded-xl border border-rose-300 bg-rose-50 px-3.5 py-2.5 text-sm text-rose-800 dark:border-rose-500/35 dark:bg-rose-500/10 dark:text-rose-200"
                >
                  {error}
                </p>
              )}

              <Button type="submit" disabled={loading} className="w-full py-2.5">
                {loading ? "Please wait..." : mode === "login" ? "Sign in" : "Create account"}
              </Button>
            </form>

            <div className="mt-5 border-t border-stone-200 pt-4 text-center text-sm text-stone-600 dark:border-white/10 dark:text-zinc-400">
              {mode === "login" ? (
                <button
                  type="button"
                  onClick={() => {
                    setMode("register");
                    setError(null);
                  }}
                  className="font-medium text-amber-800 underline decoration-amber-600/40 underline-offset-4 hover:text-amber-950 dark:text-amber-300 dark:decoration-amber-400/40 dark:hover:text-amber-200"
                >
                  Need an account? Register
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => {
                    setMode("login");
                    setError(null);
                  }}
                  className="font-medium text-amber-800 underline decoration-amber-600/40 underline-offset-4 hover:text-amber-950 dark:text-amber-300 dark:decoration-amber-400/40 dark:hover:text-amber-200"
                >
                  Already have an account? Sign in
                </button>
              )}
            </div>
          </Card>
        </div>
      </div>
    </div>
  );
}
