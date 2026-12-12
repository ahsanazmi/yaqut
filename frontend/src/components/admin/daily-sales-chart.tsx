"use client";

import { money } from "@/lib/format";

const dayFmt = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short" });

/** Single-series column chart of daily sales: one hue, no legend, per-bar hover, table for screen readers. */
export function DailySalesChart({ data, days = 30 }: { data: { date: string; total_paise: number }[]; days?: number }) {
  const byDate = new Map(data.map((d) => [d.date, d.total_paise]));
  const today = new Date();
  const series = Array.from({ length: days }, (_, i) => {
    const d = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate() - (days - 1 - i)));
    const key = d.toISOString().slice(0, 10);
    return { key, label: dayFmt.format(d), value: byDate.get(key) ?? 0 };
  });
  const max = Math.max(...series.map((s) => s.value), 1);
  const empty = series.every((s) => s.value === 0);

  return (
    <figure>
      <figcaption className="mb-3 text-sm font-medium">Sales per day, last {days} days</figcaption>
      <div className="relative h-40">
        <div className="absolute inset-x-0 bottom-0 border-t border-border" aria-hidden />
        {empty && <p className="absolute inset-0 flex items-center justify-center text-sm text-muted-foreground">No sales in this period yet</p>}
        <div className="flex h-full items-end gap-[2px]" aria-hidden>
          {series.map((s) => (
            <div key={s.key} className="group relative flex h-full flex-1 items-end justify-center">
              <div
                className="w-full max-w-6 rounded-t-[4px] bg-burgundy transition-opacity group-hover:opacity-80"
                style={{ height: s.value ? `${Math.max(2, (s.value / max) * 100)}%` : 0 }}
              />
              <div className="pointer-events-none absolute bottom-full z-10 mb-1 hidden rounded-md border bg-card px-2 py-1 text-xs whitespace-nowrap shadow-sm group-hover:block">
                <span className="text-muted-foreground">{s.label}</span> · <span className="font-medium tabular-nums">{money(s.value)}</span>
              </div>
            </div>
          ))}
        </div>
      </div>
      <div className="mt-1.5 flex justify-between text-[11px] text-muted-foreground" aria-hidden>
        <span>{series[0].label}</span>
        <span>{series[series.length - 1].label}</span>
      </div>
      <table className="sr-only">
        <caption>Sales per day</caption>
        <thead><tr><th>Date</th><th>Sales</th></tr></thead>
        <tbody>{series.map((s) => <tr key={s.key}><td>{s.label}</td><td>{money(s.value)}</td></tr>)}</tbody>
      </table>
    </figure>
  );
}
