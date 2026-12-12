"use client";

import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Mail, Search } from "lucide-react";
import { DataTable } from "@/components/dashboard/data-table";
import { EmptyState, ErrorState, FilterTabs, LoadingRows, PageHeader, Pagination, StatCard, StatusBadge } from "@/components/dashboard/ui";
import { Input } from "@/components/ui/input";
import { api } from "@/lib/api/client";
import { fmtDateTime } from "@/lib/format";
import type { Paged } from "@/lib/types";

type Subscriber = {
  id: string;
  email: string;
  status: "pending" | "confirmed" | "unsubscribed";
  source: string | null;
  created_at: string;
  confirmed_at: string | null;
  unsubscribed_at: string | null;
};
type Status = Subscriber["status"];

export default function NewsletterPage() {
  const [status, setStatus] = useState<Status | "">("confirmed");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const list = useQuery({
    queryKey: ["admin", "newsletter", status, q, page],
    queryFn: () =>
      api<Paged<Subscriber> & { counts: Record<Status, number> }>("/admin/newsletter", {
        query: { status: status || undefined, q: q || undefined, page, page_size: 50 },
      }),
    placeholderData: keepPreviousData,
  });
  const c = list.data?.counts;
  return (
    <>
      <PageHeader
        title="Newsletter"
        description="Double opt-in: an address counts only after the person clicks the confirmation link. Send campaigns only to confirmed subscribers; every email must carry the unsubscribe link."
      />
      <div className="mb-6 grid gap-3 sm:grid-cols-3">
        <StatCard label="Confirmed" value={c ? c.confirmed : "…"} />
        <StatCard label="Awaiting confirmation" value={c ? c.pending : "…"} />
        <StatCard label="Unsubscribed" value={c ? c.unsubscribed : "…"} />
      </div>
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <FilterTabs<Status>
          value={status}
          onChange={(v) => { setStatus(v); setPage(1); }}
          options={[
            { value: "confirmed", label: "Confirmed" },
            { value: "pending", label: "Pending" },
            { value: "unsubscribed", label: "Unsubscribed" },
            { value: "", label: "All" },
          ]}
        />
        <div className="relative">
          <Search className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input aria-label="Search email" placeholder="Email" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} className="h-9 w-64 bg-white pl-9" />
        </div>
      </div>
      {list.isLoading ? <LoadingRows /> : list.error ? <ErrorState error={list.error} retry={() => list.refetch()} /> : !list.data?.items.length ? (
        <EmptyState icon={Mail} title="No subscribers here" description="Sign-ups come from the form at the foot of the homepage." />
      ) : (
        <>
          <DataTable
            rows={list.data.items}
            rowKey={(s) => s.id}
            columns={[
              { header: "Email", cell: (s) => <span className="font-medium">{s.email}</span> },
              { header: "Status", cell: (s) => <StatusBadge status={s.status} /> },
              { header: "Signed up", cell: (s) => <span className="text-muted-foreground">{fmtDateTime(s.created_at)}{s.source && ` · ${s.source}`}</span> },
              { header: "Confirmed", cell: (s) => <span className="text-muted-foreground">{s.confirmed_at ? fmtDateTime(s.confirmed_at) : "-"}</span> },
            ]}
          />
          <Pagination page={page} pageSize={50} total={list.data.total} onPage={setPage} />
        </>
      )}
    </>
  );
}
