"use client";

import Image from "next/image";
import Link from "next/link";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Package } from "lucide-react";
import { EmptyState, ErrorState, FilterTabs, LoadingRows, Pagination, StatusBadge } from "@/components/dashboard/ui";
import { buttonVariants } from "@/components/ui/button";
import { api } from "@/lib/api/client";
import { fmtDate, money } from "@/lib/format";
import type { OrderSummary, Paged } from "@/lib/types";

type Tab = "open" | "completed" | "cancelled";

export default function OrdersPage() {
  const [tab, setTab] = useState<Tab | "">("");
  const [page, setPage] = useState(1);
  const q = useQuery({
    queryKey: ["orders", tab, page],
    queryFn: () => api<Paged<OrderSummary>>("/account/orders", { query: { status: tab, page, page_size: 10 } }),
  });

  return (
    <div>
      <div className="mb-6 flex flex-wrap items-center justify-between gap-4">
        <h1 className="display text-4xl">Orders</h1>
        <FilterTabs<Tab>
          value={tab}
          onChange={(v) => { setTab(v); setPage(1); }}
          options={[
            { value: "", label: "All" },
            { value: "open", label: "In progress" },
            { value: "completed", label: "Delivered" },
            { value: "cancelled", label: "Cancelled" },
          ]}
        />
      </div>
      {q.isLoading ? <LoadingRows rows={4} /> : q.isError ? <ErrorState error={q.error} retry={() => q.refetch()} /> : !q.data?.items.length ? (
        <EmptyState icon={Package} title={tab ? "No orders here" : "No orders yet"}
          description="When you buy a piece, you can follow it here from the artist's studio to your door."
          action={<Link href="/shop" className={buttonVariants({ className: "rounded-full" })}>Explore the shop</Link>} />
      ) : (
        <>
          <ul className="grid gap-3">
            {q.data.items.map((o) => (
              <li key={o.id}>
                <Link href={`/account/orders/${o.order_number}`} className="flex items-center gap-4 border bg-card p-4 transition-colors hover:border-ink/30">
                  <div className="relative aspect-[4/5] w-14 shrink-0 overflow-hidden bg-muted">
                    {o.first_item_image && <Image src={o.first_item_image} alt="" fill sizes="56px" className="object-cover" unoptimized />}
                  </div>
                  <div className="min-w-0 flex-1 text-sm">
                    <p className="truncate font-medium">
                      {o.first_item_title}{o.item_count > 1 && <span className="text-muted-foreground"> + {o.item_count - 1} more</span>}
                    </p>
                    <p className="text-muted-foreground">
                      {o.order_number} · {fmtDate(o.placed_at ?? o.created_at)}{o.store_count > 1 && ` · ${o.store_count} artists`}
                    </p>
                  </div>
                  <div className="flex flex-col items-end gap-1.5 text-sm">
                    <span className="font-medium tabular-nums">{money(o.total_paise)}</span>
                    <StatusBadge status={o.status} />
                  </div>
                </Link>
              </li>
            ))}
          </ul>
          <Pagination page={page} pageSize={10} total={q.data.total} onPage={setPage} />
        </>
      )}
    </div>
  );
}
