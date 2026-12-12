"use client";

import Link from "next/link";
import { ChevronLeft, ChevronRight, Inbox, Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import { titleCase } from "@/lib/format";

export function PageHeader({
  title,
  description,
  actions,
  back,
}: {
  title: string;
  description?: React.ReactNode;
  actions?: React.ReactNode;
  back?: { href: string; label: string };
}) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div className="space-y-1">
        {back && (
          <Link href={back.href} className="mb-2 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-ink">
            <ChevronLeft className="size-4" /> {back.label}
          </Link>
        )}
        <h1 className="display text-3xl md:text-4xl">{title}</h1>
        {description && <p className="text-sm text-muted-foreground">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  );
}

const STATUS_STYLES: Record<string, string> = {
  active: "bg-burgundy/10 text-burgundy border-burgundy/20",
  approved: "bg-burgundy/10 text-burgundy border-burgundy/20",
  verified: "bg-burgundy/10 text-burgundy border-burgundy/20",
  delivered: "bg-burgundy/10 text-burgundy border-burgundy/20",
  completed: "bg-burgundy/10 text-burgundy border-burgundy/20",
  paid: "bg-burgundy/10 text-burgundy border-burgundy/20",
  captured: "bg-burgundy/10 text-burgundy border-burgundy/20",
  processed: "bg-burgundy/10 text-burgundy border-burgundy/20",
  published: "bg-burgundy/10 text-burgundy border-burgundy/20",
  live: "bg-burgundy/10 text-burgundy border-burgundy/20",
  succeeded: "bg-burgundy/10 text-burgundy border-burgundy/20",
  connected_sandbox: "bg-burgundy/10 text-burgundy border-burgundy/20",
  imported: "bg-burgundy/10 text-burgundy border-burgundy/20",
  acknowledged: "bg-sky-50 text-sky-800 border-sky-200",
  submitted_remote: "bg-sky-50 text-sky-800 border-sky-200",
  pending_credentials: "bg-gold/15 text-[#7a5d26] border-gold/30",
  pending_approval: "bg-gold/15 text-[#7a5d26] border-gold/30",
  validation_failed: "bg-destructive/10 text-destructive border-destructive/20",
  conflict: "bg-destructive/10 text-destructive border-destructive/20",
  hidden: "bg-muted text-muted-foreground border-border",
  pending_review: "bg-gold/15 text-[#7a5d26] border-gold/30",
  submitted: "bg-gold/15 text-[#7a5d26] border-gold/30",
  pending: "bg-gold/15 text-[#7a5d26] border-gold/30",
  awaiting_acceptance: "bg-gold/15 text-[#7a5d26] border-gold/30",
  pending_payment: "bg-gold/15 text-[#7a5d26] border-gold/30",
  requested: "bg-gold/15 text-[#7a5d26] border-gold/30",
  queued: "bg-gold/15 text-[#7a5d26] border-gold/30",
  processing: "bg-sky-50 text-sky-800 border-sky-200",
  accepted: "bg-sky-50 text-sky-800 border-sky-200",
  shipped: "bg-sky-50 text-sky-800 border-sky-200",
  in_transit: "bg-sky-50 text-sky-800 border-sky-200",
  running: "bg-sky-50 text-sky-800 border-sky-200",
  rejected: "bg-destructive/10 text-destructive border-destructive/20",
  suspended: "bg-destructive/10 text-destructive border-destructive/20",
  cancelled: "bg-destructive/10 text-destructive border-destructive/20",
  failed: "bg-destructive/10 text-destructive border-destructive/20",
  dead: "bg-destructive/10 text-destructive border-destructive/20",
  error: "bg-destructive/10 text-destructive border-destructive/20",
};

export function StatusBadge({ status, className }: { status: string; className?: string }) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium whitespace-nowrap",
        STATUS_STYLES[status] ?? "bg-muted text-muted-foreground border-border",
        className,
      )}
    >
      {titleCase(status)}
    </span>
  );
}

export function EmptyState({
  title,
  description,
  action,
  icon: Icon = Inbox,
}: {
  title: string;
  description?: string;
  action?: React.ReactNode;
  icon?: React.ComponentType<{ className?: string }>;
}) {
  return (
    <div className="flex flex-col items-center justify-center gap-3 rounded-lg border border-dashed bg-paper px-6 py-16 text-center">
      <Icon className="size-8 text-gold" />
      <h3 className="display text-2xl">{title}</h3>
      {description && <p className="max-w-md text-sm text-muted-foreground">{description}</p>}
      {action}
    </div>
  );
}

export function LoadingRows({ rows = 5 }: { rows?: number }) {
  return (
    <div className="grid gap-2" aria-busy="true" aria-label="Loading">
      {Array.from({ length: rows }).map((_, i) => (
        <Skeleton key={i} className="h-12 w-full" />
      ))}
    </div>
  );
}

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={cn("animate-spin text-burgundy", className)} aria-label="Loading" />;
}

export function ErrorState({ error, retry }: { error: unknown; retry?: () => void }) {
  return (
    <div role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 p-6 text-sm">
      <p className="font-medium text-destructive">Something went wrong</p>
      <p className="mt-1 text-muted-foreground">{error instanceof Error ? error.message : "Please try again."}</p>
      {retry && (
        <Button variant="outline" size="sm" className="mt-3" onClick={retry}>
          Try again
        </Button>
      )}
    </div>
  );
}

export function Pagination({
  page,
  pageSize,
  total,
  onPage,
}: {
  page: number;
  pageSize: number;
  total: number;
  onPage: (p: number) => void;
}) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  if (pages <= 1) return null;
  return (
    <div className="mt-4 flex items-center justify-between text-sm text-muted-foreground">
      <span>
        Page {page} of {pages} · {total} total
      </span>
      <div className="flex gap-2">
        <Button variant="outline" size="sm" disabled={page <= 1} onClick={() => onPage(page - 1)}>
          <ChevronLeft /> Prev
        </Button>
        <Button variant="outline" size="sm" disabled={page >= pages} onClick={() => onPage(page + 1)}>
          Next <ChevronRight />
        </Button>
      </div>
    </div>
  );
}

export function Panel({
  title,
  description,
  actions,
  children,
  className,
}: {
  title?: string;
  description?: string;
  actions?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <section className={cn("rounded-lg border bg-card p-5 shadow-[0_1px_0_rgba(58,47,42,0.04)]", className)}>
      {(title || actions) && (
        <div className="mb-4 flex items-start justify-between gap-3">
          <div>
            {title && <h2 className="text-base font-medium">{title}</h2>}
            {description && <p className="text-sm text-muted-foreground">{description}</p>}
          </div>
          {actions}
        </div>
      )}
      {children}
    </section>
  );
}

export function StatCard({ label, value, hint }: { label: string; value: React.ReactNode; hint?: React.ReactNode }) {
  return (
    <div className="rounded-lg border bg-card p-4">
      <p className="eyebrow">{label}</p>
      <p className="mt-2 text-2xl font-medium tabular-nums">{value}</p>
      {hint && <p className="mt-1 text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
}

export function NativeSelect({
  className,
  children,
  ...props
}: React.ComponentProps<"select">) {
  return (
    <select
      className={cn(
        "h-10 w-full rounded-lg border border-input bg-white px-3 text-sm outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/40 disabled:opacity-50",
        className,
      )}
      {...props}
    >
      {children}
    </select>
  );
}

export function FilterTabs<T extends string>({
  value,
  options,
  onChange,
}: {
  value: T | "";
  options: { value: T | ""; label: string }[];
  onChange: (v: T | "") => void;
}) {
  return (
    <div className="flex flex-wrap gap-1 rounded-full border bg-paper p-1" role="tablist">
      {options.map((o) => (
        <button
          key={o.value || "all"}
          role="tab"
          aria-selected={value === o.value}
          onClick={() => onChange(o.value)}
          className={cn(
            "rounded-full px-3 py-1 text-sm transition-colors",
            value === o.value ? "bg-charcoal text-paper" : "text-ink/70 hover:bg-muted",
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}
