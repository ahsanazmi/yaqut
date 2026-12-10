"use client";

import { Fragment, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { ChevronDown, ChevronRight, FileClock } from "lucide-react";
import { EmptyState, ErrorState, LoadingRows, PageHeader, Pagination } from "@/components/dashboard/ui";
import { Input } from "@/components/ui/input";
import { api } from "@/lib/api/client";
import type { AuditEntry } from "@/lib/admin-types";
import { fmtDateTime } from "@/lib/format";
import type { Paged } from "@/lib/types";

function Json({ label, value }: { label: string; value: unknown }) {
  if (value === null || value === undefined) return null;
  return (
    <div className="min-w-0">
      <p className="eyebrow mb-1">{label}</p>
      <pre className="max-h-64 overflow-auto rounded border bg-white p-2 text-xs">{JSON.stringify(value, null, 2)}</pre>
    </div>
  );
}

export default function AdminAuditPage() {
  const [f, setF] = useState({ action: "", entity_type: "", entity_id: "", actor: "", date_from: "", date_to: "" });
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<number | null>(null);
  const q = useQuery({
    queryKey: ["admin", "audit", f, page],
    queryFn: () => api<Paged<AuditEntry>>("/admin/audit", { query: { ...f, page, page_size: 50 } }),
    placeholderData: keepPreviousData,
  });
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement>) => { setF((s) => ({ ...s, [k]: e.target.value })); setPage(1); };
  return (
    <>
      <PageHeader title="Audit log" description="Every administrative and financial change: who, what, when and from where. Entries cannot be edited." />
      <div className="mb-4 flex flex-wrap gap-2">
        <Input aria-label="Action" placeholder="Action, e.g. payout." value={f.action} onChange={set("action")} className="h-9 w-48 bg-white" />
        <Input aria-label="Entity type" placeholder="Entity type, e.g. order" value={f.entity_type} onChange={set("entity_type")} className="h-9 w-44 bg-white" />
        <Input aria-label="Entity id" placeholder="Entity id" value={f.entity_id} onChange={set("entity_id")} className="h-9 w-56 bg-white" />
        <Input aria-label="Actor email" placeholder="Actor email" value={f.actor} onChange={set("actor")} className="h-9 w-48 bg-white" />
        <Input aria-label="From date" type="date" value={f.date_from} onChange={set("date_from")} className="h-9 w-40 bg-white" />
        <Input aria-label="To date" type="date" value={f.date_to} onChange={set("date_to")} className="h-9 w-40 bg-white" />
      </div>
      {q.isLoading ? <LoadingRows /> : q.error ? <ErrorState error={q.error} retry={() => q.refetch()} /> : !q.data?.items.length ? (
        <EmptyState icon={FileClock} title="No entries match" />
      ) : (
        <div className="overflow-x-auto rounded-lg border bg-card">
          <table className="w-full text-sm">
            <thead className="border-b bg-paper text-left text-xs text-muted-foreground">
              <tr>
                <th className="w-8 p-3" />
                <th className="p-3 font-medium">When</th>
                <th className="p-3 font-medium">Who</th>
                <th className="p-3 font-medium">Action</th>
                <th className="p-3 font-medium">Entity</th>
                <th className="p-3 font-medium">IP</th>
              </tr>
            </thead>
            <tbody className="divide-y">
              {q.data.items.map((a) => (
                <Fragment key={a.id}>
                  <tr className="cursor-pointer hover:bg-muted/30" onClick={() => setOpen(open === a.id ? null : a.id)}>
                    <td className="p-3">
                      <button type="button" aria-expanded={open === a.id} aria-label="Show details" className="text-muted-foreground">
                        {open === a.id ? <ChevronDown className="size-4" /> : <ChevronRight className="size-4" />}
                      </button>
                    </td>
                    <td className="p-3 whitespace-nowrap text-muted-foreground">{fmtDateTime(a.created_at)}</td>
                    <td className="p-3">{a.actor_name ?? a.actor_email ?? "System"}{a.actor_email && a.actor_name && <div className="text-xs text-muted-foreground">{a.actor_email}</div>}</td>
                    <td className="p-3 font-mono text-xs">{a.action}</td>
                    <td className="p-3"><span className="text-muted-foreground">{a.entity_type}</span> <span className="font-mono text-xs">{a.entity_id}</span></td>
                    <td className="p-3 font-mono text-xs text-muted-foreground">{a.ip ?? "-"}</td>
                  </tr>
                  {open === a.id && (
                    <tr className="bg-paper">
                      <td />
                      <td colSpan={5} className="p-3">
                        <div className="grid gap-3 md:grid-cols-2">
                          <Json label="Before" value={a.before} />
                          <Json label="After" value={a.after} />
                        </div>
                        <p className="mt-2 text-xs text-muted-foreground">
                          Roles: {a.actor_roles?.join(", ") || "-"} · Request {a.request_id ?? "-"}
                        </p>
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {q.data && <Pagination page={page} pageSize={50} total={q.data.total} onPage={setPage} />}
    </>
  );
}
