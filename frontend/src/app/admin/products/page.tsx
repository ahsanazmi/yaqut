"use client";

import Image from "next/image";
import Link from "next/link";
import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Boxes, Search } from "lucide-react";
import { EmptyState, ErrorState, FilterTabs, LoadingRows, PageHeader, Pagination, StatusBadge } from "@/components/dashboard/ui";
import { Input } from "@/components/ui/input";
import { api } from "@/lib/api/client";
import { fmtDate, money } from "@/lib/format";
import type { Paged, ProductCard } from "@/lib/types";

const TABS = [
  { value: "pending_review", label: "Pending review" },
  { value: "active", label: "Live" },
  { value: "rejected", label: "Rejected" },
  { value: "inactive", label: "Unpublished" },
  { value: "", label: "All" },
];

export default function AdminProductsPage() {
  const [status, setStatus] = useState("pending_review");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const list = useQuery({
    queryKey: ["admin", "products", status, q, page],
    queryFn: () => api<Paged<ProductCard>>("/admin/products", { query: { status, q, page, page_size: 25 } }),
    placeholderData: keepPreviousData,
  });
  return (
    <>
      <PageHeader title="Products" description="Moderate listings before they go live, and curate featured products." />
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <FilterTabs value={status} options={TABS} onChange={(v) => { setStatus(v); setPage(1); }} />
        <div className="relative">
          <Search className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input placeholder="Product or shop" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} className="h-9 w-64 bg-white pl-9" />
        </div>
      </div>
      {list.isLoading ? <LoadingRows /> : list.error ? <ErrorState error={list.error} /> : !list.data?.items.length ? (
        <EmptyState icon={Boxes} title="Nothing to review" />
      ) : (
        <div className="overflow-x-auto rounded-lg border bg-card">
          <table className="w-full text-sm">
            <thead className="bg-muted/50 text-left text-xs text-muted-foreground">
              <tr>
                <th className="px-4 py-3 font-normal">Product</th>
                <th className="px-4 py-3 font-normal">Shop</th>
                <th className="px-4 py-3 font-normal">Price</th>
                <th className="px-4 py-3 font-normal">Status</th>
                <th className="px-4 py-3 font-normal">Created</th>
              </tr>
            </thead>
            <tbody>
              {list.data.items.map((p) => (
                <tr key={p.id} className="border-t hover:bg-muted/30">
                  <td className="px-4 py-3">
                    <Link href={`/admin/products/${p.id}`} className="flex items-center gap-3">
                      <div className="relative size-12 shrink-0 overflow-hidden rounded bg-muted">
                        {p.image_url && <Image src={p.image_url} alt="" fill sizes="48px" className="object-cover" unoptimized />}
                      </div>
                      <span className="font-medium hover:underline">{p.title}</span>
                    </Link>
                  </td>
                  <td className="px-4 py-3">{p.store_name}</td>
                  <td className="px-4 py-3">{money(p.price_paise)}</td>
                  <td className="px-4 py-3"><StatusBadge status={p.status} /></td>
                  <td className="px-4 py-3 text-muted-foreground">{fmtDate(p.created_at)}</td>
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
