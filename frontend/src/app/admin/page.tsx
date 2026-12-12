"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight } from "lucide-react";
import { DailySalesChart } from "@/components/admin/daily-sales-chart";
import { ErrorState, LoadingRows, PageHeader, Panel, StatCard, StatusBadge } from "@/components/dashboard/ui";
import { api } from "@/lib/api/client";
import type { AdminDashboard } from "@/lib/admin-types";
import { fmtDateTime, money } from "@/lib/format";

const QUEUES: { key: keyof AdminDashboard["queues"]; label: string; href: string }[] = [
  { key: "to_process", label: "Orders to process", href: "/admin/orders?queue=to_process" },
  { key: "to_dispatch", label: "Packed, awaiting dispatch", href: "/admin/orders?queue=to_dispatch" },
  { key: "in_transit", label: "With the courier", href: "/admin/orders?queue=in_transit" },
  { key: "open_returns", label: "Open return requests", href: "/admin/returns" },
  { key: "manual_refunds", label: "Manual (COD) refunds to pay", href: "/admin/finance?tab=refunds" },
  { key: "low_stock", label: "SKUs running low", href: "/admin/inventory?level=low" },
  { key: "out_of_stock", label: "SKUs out of stock", href: "/admin/inventory?level=out" },
];

export default function AdminDashboardPage() {
  const q = useQuery({ queryKey: ["admin", "dashboard"], queryFn: () => api<AdminDashboard>("/admin/dashboard") });
  const d = q.data;
  const bestMax = Math.max(1, ...(d?.best_sellers.map((s) => s.units) ?? []));
  return (
    <>
      <PageHeader title="Overview" description="YAQUT over the last 30 days. Sales figures include GST and are shown net of refunds where stated." />
      {q.isLoading ? <LoadingRows rows={6} /> : q.error ? <ErrorState error={q.error} retry={() => q.refetch()} /> : d && (
        <div className="grid gap-6">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
            <StatCard label="Net sales" value={money(d.net_sales_30d_paise)} hint={`${money(d.gross_sales_30d_paise)} gross · ${money(d.refunds_30d_paise)} refunded`} />
            <StatCard label="Orders" value={d.orders_30d.toLocaleString("en-IN")} hint={`${d.delivered_30d} delivered · ${d.cancelled_30d} cancelled`} />
            <StatCard label="Average order" value={money(d.aov_30d_paise)} />
            <StatCard label="New customers" value={d.new_customers_30d.toLocaleString("en-IN")} />
            <StatCard label="Stock at retail price" value={money(d.stock_retail_value_paise)} hint="On-hand units × selling price" />
          </div>
          <div className="grid gap-6 lg:grid-cols-[2fr_1fr]">
            <Panel>
              <DailySalesChart data={d.daily_sales} />
            </Panel>
            <Panel title="Needs attention">
              <ul className="divide-y text-sm">
                {QUEUES.map((item) => {
                  const n = d.queues[item.key];
                  return (
                    <li key={item.key}>
                      <Link href={item.href} className="flex items-center justify-between gap-3 py-2.5 hover:text-burgundy">
                        <span className={n ? "" : "text-muted-foreground"}>{item.label}</span>
                        <span className="flex items-center gap-2 tabular-nums">
                          <span className={n ? "font-medium" : "text-muted-foreground"}>{n}</span>
                          <ArrowRight className="size-3.5 text-muted-foreground" />
                        </span>
                      </Link>
                    </li>
                  );
                })}
              </ul>
            </Panel>
          </div>
          <div className="grid gap-6 lg:grid-cols-2">
            <Panel title="Best sellers" description="Units sold, last 30 days">
              {d.best_sellers.length === 0 ? (
                <p className="text-sm text-muted-foreground">No sales yet.</p>
              ) : (
                <ul className="grid gap-3 text-sm">
                  {d.best_sellers.map((s) => (
                    <li key={s.product_title}>
                      <div className="flex justify-between gap-3">
                        <span className="truncate">{s.product_title}</span>
                        <span className="tabular-nums text-muted-foreground">{s.units}</span>
                      </div>
                      <div className="mt-1 h-1.5 rounded-full bg-muted">
                        <div className="h-full rounded-full bg-gold" style={{ width: `${(s.units / bestMax) * 100}%` }} />
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </Panel>
            <Panel title="Recent orders" actions={<Link href="/admin/orders?queue=" className="text-sm text-burgundy hover:underline">All orders</Link>}>
              {d.recent_orders.length === 0 ? (
                <p className="text-sm text-muted-foreground">No orders yet.</p>
              ) : (
                <ul className="divide-y text-sm">
                  {d.recent_orders.map((o) => (
                    <li key={o.id} className="flex items-center justify-between gap-3 py-2.5">
                      <div>
                        <Link href={`/admin/orders/${o.id}`} className="font-medium hover:text-burgundy">{o.order_number}</Link>
                        <div className="text-xs text-muted-foreground">{o.placed_at && fmtDateTime(o.placed_at)}</div>
                      </div>
                      <div className="flex items-center gap-3">
                        <StatusBadge status={o.status} />
                        <span className="tabular-nums">{money(o.total_paise)}</span>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </Panel>
          </div>
        </div>
      )}
    </>
  );
}
