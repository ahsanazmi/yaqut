"use client";

import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ExternalLink, ShieldAlert } from "lucide-react";
import { AdminMappings } from "@/components/marketplace/admin-mappings";
import { JobsTable } from "@/components/marketplace/jobs-table";
import { MarketplaceOrdersList } from "@/components/marketplace/orders-list";
import { DataTable } from "@/components/dashboard/data-table";
import { EmptyState, ErrorState, FilterTabs, LoadingRows, PageHeader, Pagination, StatCard, StatusBadge } from "@/components/dashboard/ui";
import { Switch } from "@/components/ui/switch";
import { api } from "@/lib/api/client";
import { fmtDateTime } from "@/lib/format";
import { CAPABILITY_LABEL, type MarketplaceAccount, type MarketplaceInfo } from "@/lib/marketplace-types";
import type { Paged } from "@/lib/types";

type Overview = { marketplaces: MarketplaceInfo[]; queue: Record<string, number>; open_conflicts: number; live_publishing: boolean };
const TABS = ["marketplaces", "mappings", "queue", "conflicts", "accounts"] as const;
type Tab = (typeof TABS)[number];

function Accounts() {
  const [page, setPage] = useState(1);
  const q = useQuery({
    queryKey: ["admin-mkt", "accounts", page],
    queryFn: () => api<Paged<MarketplaceAccount>>("/admin/marketplaces/data/accounts", { query: { page, page_size: 25 } }),
    placeholderData: keepPreviousData,
  });
  if (q.isLoading) return <LoadingRows />;
  if (q.error) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  if (!q.data?.items.length) return <EmptyState title="No seller has connected an account yet" />;
  return (
    <>
      <DataTable
        rows={q.data.items}
        rowKey={(a) => a.id}
        columns={[
          { header: "Store", cell: (a) => a.store_name ?? "-" },
          { header: "Marketplace", cell: (a) => <>{a.marketplace_name}<div className="text-xs text-muted-foreground">{a.display_name}</div></> },
          { header: "Status", cell: (a) => <><StatusBadge status={a.status} />{a.last_error && <div className="mt-1 text-xs text-destructive">{a.last_error}</div>}</> },
          { header: "External ID", cell: (a) => <span className="font-mono text-xs">{a.external_account_id ?? "-"}</span> },
          { header: "Last order check", cell: (a) => <span className="text-xs text-muted-foreground">{fmtDateTime(a.last_order_sync_at)}</span> },
        ]}
      />
      <Pagination page={page} pageSize={25} total={q.data.total} onPage={setPage} />
    </>
  );
}

export default function AdminMarketplacesPage() {
  const qc = useQueryClient();
  const initial = useSearchParams().get("tab");
  const [tab, setTab] = useState<Tab>(TABS.includes(initial as Tab) ? (initial as Tab) : "marketplaces");
  const q = useQuery({ queryKey: ["admin-mkt", "overview"], queryFn: () => api<Overview>("/admin/marketplaces"), refetchInterval: 15_000 });
  const toggle = useMutation({
    mutationFn: ({ code, is_enabled }: { code: string; is_enabled: boolean }) => api(`/admin/marketplaces/${code}`, { method: "PUT", body: { is_enabled } }),
    onSuccess: (_, v) => { qc.invalidateQueries({ queryKey: ["admin-mkt"] }); toast.success(v.is_enabled ? "Enabled" : "Switched off"); },
    onError: (e) => toast.error(e.message),
  });
  const d = q.data;
  return (
    <>
      <PageHeader title="Marketplaces" description="External channels, category mappings and the sync queue. Integrations use official APIs only." />
      {q.isLoading ? <LoadingRows rows={4} /> : q.error || !d ? <ErrorState error={q.error} retry={() => q.refetch()} /> : (
        <>
          {!d.live_publishing && (
            <p className="mb-4 flex items-start gap-2 rounded-lg border border-gold/40 bg-gold/10 p-3 text-sm">
              <ShieldAlert className="mt-0.5 size-4 shrink-0 text-[#7a5d26]" />
              Live publishing is off on this server (MARKETPLACE_LIVE_PUBLISHING=false). Only the sandbox can publish until a real adapter is approved and the flag is enabled.
            </p>
          )}
          <div className="mb-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <StatCard label="Queued jobs" value={d.queue.queued ?? 0} />
            <StatCard label="Failed / gave up" value={(d.queue.failed ?? 0) + (d.queue.dead ?? 0)} />
            <StatCard label="Succeeded" value={d.queue.succeeded ?? 0} />
            <StatCard label="Oversell conflicts" value={d.open_conflicts} hint="Imported orders without stock" />
          </div>
          <div className="mb-5">
            <FilterTabs
              value={tab}
              onChange={(v) => setTab((v || "marketplaces") as Tab)}
              options={[
                { value: "marketplaces", label: "Marketplaces" },
                { value: "mappings", label: "Category mapping" },
                { value: "queue", label: "Sync queue" },
                { value: "conflicts", label: d.open_conflicts ? `Orders (${d.open_conflicts} conflicts)` : "Orders" },
                { value: "accounts", label: "Seller accounts" },
              ]}
            />
          </div>
          {tab === "marketplaces" && (
            <div className="grid gap-4 lg:grid-cols-2">
              {d.marketplaces.map((m) => (
                <article key={m.code} className="rounded-lg border bg-card p-5">
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <h3 className="display text-2xl">{m.name}</h3>
                      <p className="mt-1 text-sm text-muted-foreground">{m.description}</p>
                    </div>
                    <label className="flex items-center gap-2 text-sm">
                      <Switch checked={m.is_enabled} disabled={toggle.isPending || (!m.has_adapter && !m.is_enabled)} onCheckedChange={(v: boolean) => toggle.mutate({ code: m.code, is_enabled: v })} aria-label={`Enable ${m.name}`} />
                      {m.is_enabled ? "On" : "Off"}
                    </label>
                  </div>
                  <div className="mt-3 flex flex-wrap gap-1">
                    <span className={`rounded-full border px-2 py-0.5 text-xs ${m.has_adapter ? "border-emerald/30 bg-emerald/10 text-emerald" : "bg-muted text-muted-foreground"}`}>
                      {m.has_adapter ? (m.environment === "sandbox" ? "Sandbox adapter" : "Adapter installed") : "No adapter: awaiting API access"}
                    </span>
                    {m.capabilities.map((c) => <span key={c} className="rounded-full border bg-paper px-2 py-0.5 text-xs">{CAPABILITY_LABEL[c] ?? c}</span>)}
                  </div>
                  <p className="mt-3 text-xs text-muted-foreground"><span className="font-medium text-ink">Before activation:</span> {m.requirements}</p>
                  <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
                    <span>{m.account_count ?? 0} connected account(s) · {m.live_listings ?? 0} live listing(s)</span>
                    {m.docs_url && <a href={m.docs_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-emerald underline">Official docs <ExternalLink className="size-3" /></a>}
                  </div>
                </article>
              ))}
            </div>
          )}
          {tab === "mappings" && <AdminMappings marketplaces={d.marketplaces} />}
          {tab === "queue" && <JobsTable basePath="/admin/marketplaces/data/jobs" queryKey="admin-mkt" />}
          {tab === "conflicts" && <MarketplaceOrdersList basePath="/admin/marketplaces/data/orders" queryKey="admin-mkt" initialStatus={d.open_conflicts ? "conflict" : ""} />}
          {tab === "accounts" && <Accounts />}
        </>
      )}
    </>
  );
}
