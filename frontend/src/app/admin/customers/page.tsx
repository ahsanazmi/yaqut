"use client";

import Link from "next/link";
import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Search, Users } from "lucide-react";
import { DataTable } from "@/components/dashboard/data-table";
import { EmptyState, ErrorState, FilterTabs, LoadingRows, PageHeader, Pagination, StatusBadge } from "@/components/dashboard/ui";
import { Input } from "@/components/ui/input";
import { api } from "@/lib/api/client";
import type { CustomerRow } from "@/lib/admin-types";
import { fmtDate, money } from "@/lib/format";
import type { Paged } from "@/lib/types";

export default function AdminCustomersPage() {
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const list = useQuery({
    queryKey: ["admin", "customers", status, q, page],
    queryFn: () => api<Paged<CustomerRow>>("/admin/customers", { query: { status, q, page, page_size: 25 } }),
    placeholderData: keepPreviousData,
  });
  return (
    <>
      <PageHeader title="Customers" description="Shopper accounts, their orders and account status." />
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <FilterTabs
          value={status}
          options={[{ value: "", label: "All" }, { value: "active", label: "Active" }, { value: "suspended", label: "Suspended" }]}
          onChange={(v) => { setStatus(v); setPage(1); }}
        />
        <div className="relative">
          <Search className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input aria-label="Search customers" placeholder="Name, email or phone" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} className="h-9 w-64 bg-white pl-9" />
        </div>
      </div>
      {list.isLoading ? <LoadingRows /> : list.error ? <ErrorState error={list.error} retry={() => list.refetch()} /> : !list.data?.items.length ? (
        <EmptyState icon={Users} title="No customers found" />
      ) : (
        <DataTable
          rows={list.data.items}
          rowKey={(u) => u.id}
          columns={[
            { header: "Customer", cell: (u) => <><Link href={`/admin/customers/${u.id}`} className="font-medium hover:text-burgundy">{u.full_name ?? u.email}</Link><div className="text-xs text-muted-foreground">{u.email}</div></> },
            { header: "Phone", cell: (u) => u.phone ?? "-" },
            { header: "Status", cell: (u) => <><StatusBadge status={u.status} />{!u.email_verified && <div className="mt-1 text-xs text-muted-foreground">Email unverified</div>}</> },
            { header: "Joined", cell: (u) => <span className="text-muted-foreground">{fmtDate(u.created_at)}</span> },
            { header: "Orders", align: "right", cell: (u) => u.order_count },
            { header: "Spend", align: "right", cell: (u) => money(u.total_spend_paise) },
          ]}
        />
      )}
      {list.data && <Pagination page={page} pageSize={25} total={list.data.total} onPage={setPage} />}
    </>
  );
}
