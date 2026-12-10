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
import type { AdminOrderRow } from "@/lib/admin-types";
import { fmtDateTime, money } from "@/lib/format";
import type { Paged } from "@/lib/types";

const TABS = [
  { value: "", label: "All" },
  { value: "pending_payment", label: "Awaiting payment" },
  { value: "placed", label: "New" },
  { value: "processing", label: "Processing" },
  { value: "partially_shipped", label: "Part shipped" },
  { value: "shipped", label: "Shipped" },
  { value: "delivered", label: "Delivered" },
  { value: "cancelled", label: "Cancelled" },
];

export default function AdminOrdersPage() {
  const params = useSearchParams();
  const [status, setStatus] = useState(params.get("status") ?? "");
  const [filters, setFilters] = useState({ q: "", payment_status: "", payment_method: "", date_from: "", date_to: "" });
  const [page, setPage] = useState(1);
  const list = useQuery({
    queryKey: ["admin", "orders", status, filters, page],
    queryFn: () => api<Paged<AdminOrderRow>>("/admin/orders", { query: { status, ...filters, page, page_size: 25 } }),
    placeholderData: keepPreviousData,
  });
  const set = (k: keyof typeof filters) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => {
    setFilters((f) => ({ ...f, [k]: e.target.value }));
    setPage(1);
  };

  return (
    <>
      <PageHeader title="Orders" description="Every customer order, with its per-store parcels, payments and refunds." />
      <div className="mb-3">
        <FilterTabs value={status} options={TABS} onChange={(v) => { setStatus(v); setPage(1); }} />
      </div>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div className="relative">
          <Search className="absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input aria-label="Search orders" placeholder="Order number or email" value={filters.q} onChange={set("q")} className="h-9 w-64 bg-white pl-9" />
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
            { header: "Order", cell: (o) => <Link href={`/admin/orders/${o.id}`} className="font-medium hover:text-emerald">{o.order_number}</Link> },
            { header: "Placed", cell: (o) => <span className="whitespace-nowrap text-muted-foreground">{fmtDateTime(o.created_at)}</span> },
            { header: "Customer", cell: (o) => <>{o.customer_name ?? "-"}<div className="text-xs text-muted-foreground">{o.contact_email}</div></> },
            { header: "Stores", cell: (o) => `${o.store_count} · ${o.item_count} item${o.item_count === 1 ? "" : "s"}` },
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
