"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Receipt, Search } from "lucide-react";
import { DataTable } from "@/components/dashboard/data-table";
import { EmptyState, ErrorState, FilterTabs, LoadingRows, NativeSelect, PageHeader, Pagination, StatusBadge } from "@/components/dashboard/ui";
import { Input } from "@/components/ui/input";
import { api } from "@/lib/api/client";
import type { AdminOrderRow, OrderQueueCounts } from "@/lib/admin-types";
import { fmtDateTime, money } from "@/lib/format";
import type { Paged } from "@/lib/types";

const QUEUES = [
  { value: "to_process", label: "To process" },
  { value: "to_dispatch", label: "To dispatch" },
  { value: "in_transit", label: "In transit" },
  { value: "returns", label: "Returns" },
  { value: "unpaid", label: "Awaiting payment" },
  { value: "delivered", label: "Delivered" },
  { value: "cancelled", label: "Cancelled" },
  { value: "", label: "All" },
];
const COUNTED = new Set(["to_process", "to_dispatch", "in_transit", "returns", "unpaid"]);

export default function AdminOrdersPage() {
  const params = useSearchParams();
  const [queue, setQueue] = useState(params.get("queue") ?? "to_process");
  const [filters, setFilters] = useState({ q: "", payment_status: "", payment_method: "", date_from: "", date_to: "" });
  const [page, setPage] = useState(1);
  const list = useQuery({
    queryKey: ["admin", "orders", queue, filters, page],
    queryFn: () => api<Paged<AdminOrderRow>>("/admin/orders", { query: { queue, ...filters, page, page_size: 25 } }),
    placeholderData: keepPreviousData,
  });
  const counts = useQuery({
    queryKey: ["admin", "order-counts"],
    queryFn: () => api<OrderQueueCounts>("/admin/orders/counts"),
    refetchInterval: 60_000,
  });
  const tabs = QUEUES.map((t) => {
    const n = counts.data?.[t.value];
    return COUNTED.has(t.value) && n ? { ...t, label: `${t.label} (${n})` } : t;
  });
  const set = (k: keyof typeof filters) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => {
    setFilters((f) => ({ ...f, [k]: e.target.value }));
    setPage(1);
  };

  return (
    <>
      <PageHeader title="Orders" description="Work queues, oldest first. Open an order to process, pack, dispatch or refund it." />
      <div className="mb-3">
        <FilterTabs value={queue} options={tabs} onChange={(v) => { setQueue(v); setPage(1); }} />
      </div>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div className="relative">
          <Search className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input aria-label="Search orders" placeholder="Order number, email or SKU" value={filters.q} onChange={set("q")} className="h-9 w-64 bg-white pl-9" />
        </div>
        <NativeSelect aria-label="Payment status" value={filters.payment_status} onChange={set("payment_status")} className="h-9 w-40">
          <option value="">Any payment</option>
          {["pending", "paid", "cod_pending", "cod_collected", "partially_refunded", "refunded", "failed", "expired"].map((s) => (
            <option key={s} value={s}>{s.replaceAll("_", " ")}</option>
          ))}
        </NativeSelect>
        <NativeSelect aria-label="Payment method" value={filters.payment_method} onChange={set("payment_method")} className="h-9 w-36">
          <option value="">Any method</option>
          <option value="razorpay">Online</option>
          <option value="cod">Cash on delivery</option>
        </NativeSelect>
        <Input aria-label="From date" type="date" value={filters.date_from} onChange={set("date_from")} className="h-9 w-40 bg-white" />
        <Input aria-label="To date" type="date" value={filters.date_to} onChange={set("date_to")} className="h-9 w-40 bg-white" />
      </div>
      {list.isLoading ? <LoadingRows /> : list.error ? <ErrorState error={list.error} retry={() => list.refetch()} /> : !list.data?.items.length ? (
        <EmptyState icon={Receipt} title="No orders match" description="Change the filters to see more." />
      ) : (
        <DataTable
          rows={list.data.items}
          rowKey={(o) => o.id}
          columns={[
            { header: "Order", cell: (o) => <Link href={`/admin/orders/${o.id}`} className="font-medium hover:text-burgundy">{o.order_number}</Link> },
            { header: "Placed", cell: (o) => <span className="whitespace-nowrap text-muted-foreground">{fmtDateTime(o.created_at)}</span> },
            { header: "Customer", cell: (o) => <>{o.customer_name ?? "-"}<div className="text-xs text-muted-foreground">{o.contact_email}</div></> },
            { header: "Items", cell: (o) => <>{o.item_count} item{o.item_count === 1 ? "" : "s"}{o.city && <div className="text-xs text-muted-foreground">{o.city}</div>}{o.open_returns > 0 && <div className="text-xs text-burgundy">{o.open_returns} open return{o.open_returns === 1 ? "" : "s"}</div>}</> },
            { header: "Status", cell: (o) => <StatusBadge status={o.status} /> },
            { header: "Payment", cell: (o) => <><StatusBadge status={o.payment_status} /><div className="mt-1 text-xs text-muted-foreground">{o.payment_method === "cod" ? "COD" : "Online"}</div></> },
            {
              header: "Total",
              align: "right",
              cell: (o) => <>{money(o.total_paise)}{o.refunded_paise > 0 && <div className="text-xs text-destructive">−{money(o.refunded_paise)} refunded</div>}</>,
            },
          ]}
        />
      )}
      {list.data && <Pagination page={page} pageSize={25} total={list.data.total} onPage={setPage} />}
    </>
  );
}
