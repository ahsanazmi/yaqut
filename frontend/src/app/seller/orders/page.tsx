"use client";

import Image from "next/image";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Receipt, Search } from "lucide-react";
import { EmptyState, ErrorState, FilterTabs, LoadingRows, PageHeader, Pagination, StatusBadge } from "@/components/dashboard/ui";
import { Input } from "@/components/ui/input";
import { api } from "@/lib/api/client";
import { fmtDateTime, money } from "@/lib/format";
import type { Paged, SellerOrderSummary } from "@/lib/types";

type Tab = "new" | "to_ship" | "shipped" | "delivered" | "cancelled";
const TABS: { value: Tab | ""; label: string }[] = [
  { value: "", label: "All" },
  { value: "new", label: "New" },
  { value: "to_ship", label: "To ship" },
  { value: "shipped", label: "Shipped" },
  { value: "delivered", label: "Delivered" },
  { value: "cancelled", label: "Cancelled" },
];

export default function SellerOrdersPage() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const tab = (params.get("tab") ?? "") as Tab | "";
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const list = useQuery({
    queryKey: ["seller", "orders", tab, q, page],
    queryFn: () => api<Paged<SellerOrderSummary>>("/seller/orders", { query: { tab, q, page, page_size: 20 } }),
    placeholderData: keepPreviousData,
  });

  return (
    <>
      <PageHeader title="Orders" description="Accept new orders, add tracking and confirm delivery." />
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <FilterTabs<Tab> value={tab} options={TABS} onChange={(v) => { setPage(1); router.replace(v ? `${pathname}?tab=${v}` : pathname); }} />
        <div className="relative">
          <Search className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input placeholder="Order number" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} className="h-9 w-56 bg-white pl-9" />
        </div>
      </div>
      {list.isLoading ? <LoadingRows /> : list.error ? <ErrorState error={list.error} retry={() => list.refetch()} /> : !list.data?.items.length ? (
        <EmptyState icon={Receipt} title={tab || q ? "No orders here" : "No orders yet"}
          description="When customers buy your work, orders appear here. You'll also get an email." />
      ) : (
        <div className="overflow-hidden rounded-lg border bg-card">
          <table className="w-full text-sm">
            <thead className="border-b bg-paper text-left text-xs text-muted-foreground">
              <tr><th className="p-3 font-medium">Order</th><th className="p-3 font-medium">Items</th><th className="hidden p-3 font-medium md:table-cell">Customer</th><th className="p-3 text-right font-medium">Total</th><th className="p-3 font-medium">Status</th></tr>
            </thead>
            <tbody className="divide-y">
              {list.data.items.map((o) => (
                <tr key={o.id} className="hover:bg-paper">
                  <td className="p-3">
                    <Link href={`/seller/orders/${o.id}`} className="font-medium hover:text-emerald">{o.sub_order_number}</Link>
                    <p className="text-xs text-muted-foreground">{fmtDateTime(o.placed_at ?? o.created_at)}</p>
                  </td>
                  <td className="p-3">
                    <div className="flex items-center gap-3">
                      <div className="relative size-10 shrink-0 overflow-hidden rounded bg-muted">
                        {o.first_item_image && <Image src={o.first_item_image} alt="" fill sizes="40px" className="object-cover" unoptimized />}
                      </div>
                      <span className="line-clamp-2">{o.first_item_title}{o.item_count > 1 && <span className="text-muted-foreground"> ({o.item_count} pcs)</span>}</span>
                    </div>
                  </td>
                  <td className="hidden p-3 md:table-cell">{o.customer_name}<p className="text-xs text-muted-foreground">{o.city}</p></td>
                  <td className="p-3 text-right tabular-nums">{money(o.total_paise)}<p className="text-xs text-muted-foreground">{o.payment_method === "cod" ? "COD" : "Prepaid"}</p></td>
                  <td className="p-3">
                    <StatusBadge status={o.status} />
                    {o.open_returns > 0 && <p className="mt-1 text-xs text-[#7a5d26]">{o.open_returns} return request{o.open_returns > 1 ? "s" : ""}</p>}
                  </td>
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
