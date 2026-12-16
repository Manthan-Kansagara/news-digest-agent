import type { ButtonHTMLAttributes, HTMLAttributes, InputHTMLAttributes } from "react";
import { cn } from "../../lib/utils";

export function Card({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn(
        "rounded-2xl border border-stone-200/90 bg-white/95 p-5 shadow-panel backdrop-blur-xl dark:border-white/10 dark:bg-[#111520]/85 dark:shadow-panel-dark",
        className
      )}
      {...props}
    />
  );
}

type ButtonVariant = "primary" | "secondary" | "danger" | "ghost";

export function Button({
  variant = "primary",
  className,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: ButtonVariant }) {
  const styles: Record<ButtonVariant, string> = {
    primary:
      "bg-stone-900 text-amber-50 font-semibold shadow-sm hover:bg-stone-800 disabled:opacity-50 dark:bg-gradient-to-r dark:from-amber-400 dark:via-amber-500 dark:to-orange-500 dark:text-zinc-950 dark:shadow-glow dark:hover:brightness-105 dark:disabled:shadow-none",
    secondary:
      "border border-stone-300 bg-white text-stone-800 hover:border-stone-400 hover:bg-stone-50 disabled:opacity-50 dark:border-white/15 dark:bg-white/[0.04] dark:text-zinc-200 dark:hover:border-white/25 dark:hover:bg-white/[0.08]",
    danger:
      "border border-rose-300 bg-rose-50 text-rose-800 hover:bg-rose-100 disabled:opacity-50 dark:border-rose-500/40 dark:bg-rose-500/15 dark:text-rose-200 dark:hover:bg-rose-500/25",
    ghost:
      "text-stone-600 hover:bg-stone-100 hover:text-stone-900 dark:text-zinc-400 dark:hover:bg-white/[0.06] dark:hover:text-zinc-100",
  };
  return (
    <button
      className={cn(
        "inline-flex items-center justify-center gap-2 rounded-xl px-4 py-2 text-sm font-medium transition duration-150 active:scale-[0.99] disabled:cursor-not-allowed",
        styles[variant],
        className
      )}
      {...props}
    />
  );
}

export function Input({ className, ...props }: InputHTMLAttributes<HTMLInputElement>) {
  return (
    <input
      className={cn(
        "w-full rounded-xl border border-stone-300 bg-white px-3.5 py-2.5 text-sm text-stone-900 placeholder:text-stone-400 transition focus:border-amber-600 focus:outline-none focus:ring-2 focus:ring-amber-600/20 dark:border-white/12 dark:bg-[#0b0e16]/90 dark:text-zinc-100 dark:placeholder:text-zinc-500 dark:focus:border-amber-400/70 dark:focus:ring-amber-400/20",
        className
      )}
      {...props}
    />
  );
}

type BadgeTone = "green" | "amber" | "red" | "slate";

export function Badge({
  tone = "slate",
  className,
  ...props
}: HTMLAttributes<HTMLSpanElement> & { tone?: BadgeTone }) {
  const tones: Record<BadgeTone, string> = {
    green:
      "border-emerald-300 bg-emerald-50 text-emerald-800 dark:border-emerald-400/30 dark:bg-emerald-500/10 dark:text-emerald-300",
    amber:
      "border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-400/35 dark:bg-amber-400/10 dark:text-amber-300",
    red: "border-rose-300 bg-rose-50 text-rose-800 dark:border-rose-400/35 dark:bg-rose-500/10 dark:text-rose-300",
    slate:
      "border-stone-200 bg-stone-100 text-stone-700 dark:border-white/10 dark:bg-white/[0.05] dark:text-zinc-300",
  };
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-medium tracking-wide",
        tones[tone],
        className
      )}
      {...props}
    />
  );
}
