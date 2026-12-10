"use client";

import Image from "next/image";
import Link from "next/link";
import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Package, Plus, Search } from "lucide-react";
import { EmptyState, ErrorState, FilterTabs, LoadingRows, PageHeader, Pagination, StatusBadge } from "@/components/dashboard/ui";
import { buttonVariants } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { api } from "@/lib/api/client";
import { fmtDate, money } from "@/lib/format";
import type { Paged, ProductCard } from "@/lib/types";

const TABS = [
  { value: "", label: "All" },
  { value: "active", label: "Live" },
  { value: "pending_review", label: "In review" },
  { value: "draft", label: "Drafts" },
  { value: "inactive", label: "Unpublished" },
  { value: "rejected", label: "Rejected" },
] as const;

export default function SellerProductsPage() {
  const [status, setStatus] = useState<string>("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const list = useQuery({
    queryKey: ["seller", "products", status, q, page],
    queryFn: () => api<Paged<ProductCard>>("/seller/products", { query: { status, q, page, page_size: 20 } }),
    placeholderData: keepPreviousData,
  });

  return (
    <>
      <PageHeader
        title="Products"
        description="Create listings, manage variants and send them for review."
        actions={
          <Link href="/seller/products/new" className={buttonVariants({ className: "rounded-full" })}>
            <Plus /> New product
          </Link>
        }
      />
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <FilterTabs value={status} options={TABS as unknown as { value: string; label: string }[]} onChange={(v) => { setStatus(v); setPage(1); }} />
        <div className="relative">
          <Search className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input placeholder="Search products" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} className="h-9 w-64 bg-white pl-9" />
        </div>
      </div>
      {list.isLoading ? (
        <LoadingRows />
      ) : list.error ? (
        <ErrorState error={list.error} retry={() => list.refetch()} />
      ) : !list.data?.items.length ? (
        <EmptyState
          icon={Package}
          title={status || q ? "No matching products" : "No products yet"}
          description="Add your first calligraphy piece: upload photos, set prices and stock, then submit it for review."
          action={<Link href="/seller/products/new" className={buttonVariants({ className: "rounded-full" })}>Create a product</Link>}
        />
      ) : (
        <div className="overflow-hidden rounded-lg border bg-card">
          <table className="w-full text-sm">
            <thead className="bg-muted/50 text-left text-xs text-muted-foreground">
              <tr>
                <th className="px-4 py-3 font-normal">Product</th>
                <th className="px-4 py-3 font-normal">Status</th>
                <th className="hidden px-4 py-3 font-normal md:table-cell">Price</th>
                <th className="hidden px-4 py-3 font-normal md:table-cell">Stock</th>
                <th className="hidden px-4 py-3 font-normal lg:table-cell">Created</th>
              </tr>
            </thead>
            <tbody>
              {list.data.items.map((p) => (
                <tr key={p.id} className="border-t hover:bg-muted/30">
                  <td className="px-4 py-3">
                    <Link href={`/seller/products/${p.id}`} className="flex items-center gap-3">
                      <div className="relative size-12 shrink-0 overflow-hidden rounded bg-muted">
                        {p.image_url && <Image src={p.image_url} alt="" fill sizes="48px" className="object-cover" unoptimized />}
                      </div>
                      <span className="font-medium hover:underline">{p.title}</span>
                    </Link>
                  </td>
                  <td className="px-4 py-3"><StatusBadge status={p.status} /></td>
                  <td className="hidden px-4 py-3 md:table-cell">{money(p.price_paise)}</td>
                  <td className="hidden px-4 py-3 md:table-cell">{p.stock_total ?? "-"}</td>
                  <td className="hidden px-4 py-3 text-muted-foreground lg:table-cell">{fmtDate(p.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {list.data && <Pagination page={page} pageSize={20} total={list.data.total} onPage={setPage} />}
    </>
  );
}
