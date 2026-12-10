"use client";

import Link from "next/link";
import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Search, Store } from "lucide-react";
import { EmptyState, ErrorState, FilterTabs, LoadingRows, PageHeader, Pagination, StatusBadge } from "@/components/dashboard/ui";
import { Input } from "@/components/ui/input";
import { api } from "@/lib/api/client";
import { fmtDate } from "@/lib/format";
import type { Paged } from "@/lib/types";

type Row = {
  id: string;
  status: string;
  legal_name: string;
  shop_name: string | null;
  shop_slug: string | null;
  email: string;
  contact_phone: string;
  gstin: string | null;
  product_count: number;
  submitted_at: string | null;
  created_at: string;
};

const TABS = [
  { value: "submitted", label: "Pending approval" },
  { value: "approved", label: "Approved" },
  { value: "rejected", label: "Rejected" },
  { value: "suspended", label: "Suspended" },
  { value: "draft", label: "Drafts" },
  { value: "", label: "All" },
];

export default function AdminSellersPage() {
  const [status, setStatus] = useState("submitted");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const list = useQuery({
    queryKey: ["admin", "sellers", status, q, page],
    queryFn: () => api<Paged<Row>>("/admin/sellers", { query: { status, q, page, page_size: 25 } }),
    placeholderData: keepPreviousData,
  });
  return (
    <>
      <PageHeader title="Sellers" description="Review applications, verify documents and manage seller accounts." />
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <FilterTabs value={status} options={TABS} onChange={(v) => { setStatus(v); setPage(1); }} />
        <div className="relative">
          <Search className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input placeholder="Shop, name or email" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} className="h-9 w-64 bg-white pl-9" />
        </div>
      </div>
      {list.isLoading ? <LoadingRows /> : list.error ? <ErrorState error={list.error} /> : !list.data?.items.length ? (
        <EmptyState icon={Store} title="No sellers here" />
      ) : (
        <div className="overflow-x-auto rounded-lg border bg-card">
          <table className="w-full text-sm">
            <thead className="bg-muted/50 text-left text-xs text-muted-foreground">
              <tr>
                <th className="px-4 py-3 font-normal">Shop</th>
                <th className="px-4 py-3 font-normal">Owner</th>
                <th className="px-4 py-3 font-normal">Status</th>
                <th className="px-4 py-3 font-normal">Products</th>
                <th className="px-4 py-3 font-normal">Submitted</th>
              </tr>
            </thead>
            <tbody>
              {list.data.items.map((s) => (
                <tr key={s.id} className="border-t hover:bg-muted/30">
                  <td className="px-4 py-3"><Link href={`/admin/sellers/${s.id}`} className="font-medium hover:underline">{s.shop_name}</Link></td>
                  <td className="px-4 py-3">{s.legal_name}<div className="text-xs text-muted-foreground">{s.email}</div></td>
                  <td className="px-4 py-3"><StatusBadge status={s.status} /></td>
                  <td className="px-4 py-3">{s.product_count}</td>
                  <td className="px-4 py-3 text-muted-foreground">{fmtDate(s.submitted_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {list.data && <Pagination page={page} pageSize={25} total={list.data.total} onPage={setPage} />}
    </>
  );
}
