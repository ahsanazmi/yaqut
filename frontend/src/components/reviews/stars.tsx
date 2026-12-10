"use client";

import { Star } from "lucide-react";
import { cn } from "@/lib/utils";

/** Read-only star rating; the numeric value is always exposed to assistive tech. */
export function Stars({ value, size = "sm", className }: { value: number; size?: "sm" | "md"; className?: string }) {
  const px = size === "md" ? "size-5" : "size-3.5";
  return (
    <span className={cn("inline-flex items-center gap-0.5", className)} role="img" aria-label={`${value.toFixed(1)} out of 5 stars`}>
      {[1, 2, 3, 4, 5].map((i) => (
        <Star key={i} aria-hidden className={cn(px, i <= Math.round(value) ? "fill-gold text-gold" : "text-ink/20")} />
      ))}
    </span>
  );
}

const WORDS = ["", "Poor", "Fair", "Good", "Very good", "Excellent"];

/** Radio-group star input: keyboard and screen-reader friendly. */
export function StarInput({ value, onChange, name = "rating" }: { value: number; onChange: (v: number) => void; name?: string }) {
  return (
    <fieldset className="grid gap-1">
      <legend className="text-[0.8rem] font-medium text-ink/80">Your rating</legend>
      <div className="flex items-center gap-1">
        {[1, 2, 3, 4, 5].map((i) => (
          <label key={i} className="cursor-pointer rounded p-0.5 focus-within:ring-2 focus-within:ring-ring">
            <input type="radio" name={name} value={i} checked={value === i} onChange={() => onChange(i)} className="sr-only" aria-label={`${i} star${i > 1 ? "s" : ""}, ${WORDS[i]}`} />
            <Star aria-hidden className={cn("size-7 transition-colors", i <= value ? "fill-gold text-gold" : "text-ink/25 hover:text-gold")} />
          </label>
        ))}
        <span className="ml-2 text-sm text-muted-foreground">{WORDS[value] ?? ""}</span>
      </div>
    </fieldset>
  );
}

/** Horizontal bars for the 5→1 star breakdown (single series, values labelled). */
export function RatingBreakdown({ distribution, count, onPick, active }: { distribution: Record<string, number>; count: number; onPick?: (r: number | null) => void; active?: number | null }) {
  return (
    <ul className="grid gap-1.5 text-sm">
      {[5, 4, 3, 2, 1].map((r) => {
        const n = distribution[String(r)] ?? 0;
        const pct = count ? Math.round((n / count) * 100) : 0;
        const Tag = onPick ? "button" : "div";
        return (
          <li key={r}>
            <Tag
              {...(onPick ? { type: "button" as const, onClick: () => onPick(active === r ? null : r), "aria-pressed": active === r } : {})}
              className={cn("grid w-full grid-cols-[3rem_1fr_3rem] items-center gap-2 text-left", onPick && "rounded hover:bg-muted/50", active === r && "font-medium")}
            >
              <span>{r} star</span>
              <span className="h-2 overflow-hidden rounded-full bg-muted" aria-hidden>
                <span className="block h-full rounded-r-[4px] bg-gold" style={{ width: `${pct}%` }} />
              </span>
              <span className="text-right tabular-nums text-muted-foreground">{n}</span>
            </Tag>
          </li>
        );
      })}
    </ul>
  );
}
