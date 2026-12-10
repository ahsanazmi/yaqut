"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight } from "lucide-react";
import { DailySalesChart } from "@/components/seller/daily-sales-chart";
import { ErrorState, LoadingRows, PageHeader, Panel, StatCard } from "@/components/dashboard/ui";
import { api } from "@/lib/api/client";
import type { AdminDashboard } from "@/lib/admin-types";
import { money } from "@/lib/format";

const QUEUES: { key: keyof AdminDashboard["queues"]; label: string; href: string }[] = [
  { key: "seller_applications", label: "Seller applications to review", href: "/admin/sellers" },
  { key: "products_to_review", label: "Products awaiting moderation", href: "/admin/products" },
  { key: "orders_awaiting_acceptance", label: "Parcels awaiting seller acceptance", href: "/admin/orders?status=placed" },
  { key: "open_returns", label: "Open return requests", href: "/admin/orders" },
  { key: "manual_refunds", label: "Manual refunds to pay", href: "/admin/finance?tab=refunds" },
  { key: "payouts_processing", label: "Payouts awaiting bank transfer", href: "/admin/finance?tab=payouts" },
];

export default function AdminDashboardPage() {
  const q = useQuery({ queryKey: ["admin", "dashboard"], queryFn: () => api<AdminDashboard>("/admin/dashboard") });
  const d = q.data;
  const topMax = Math.max(1, ...(d?.top_sellers.map((s) => s.sales_paise) ?? []));
  return (
    <>
      <PageHeader title="Marketplace overview" description="The last 30 days across every store, net of refunds." />
      {q.isLoading ? <LoadingRows rows={6} /> : q.error ? <ErrorState error={q.error} retry={() => q.refetch()} /> : d && (
        <div className="grid gap-6">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
            <StatCard label="Gross sales" value={money(d.gmv_30d_paise)} />
            <StatCard label="Orders" value={d.orders_30d.toLocaleString("en-IN")} />
            <StatCard label="Average order" value={money(d.aov_30d_paise)} />
            <StatCard label="Commission earned" value={money(d.commission_30d_paise)} />
            <StatCard label="New customers" value={d.new_customers_30d.toLocaleString("en-IN")} />
          </div>
          <div className="grid gap-6 lg:grid-cols-[2fr_1fr]">
            <Panel>
              <DailySalesChart data={d.daily_sales} />
            </Panel>
            <Panel title="Needs attention">
              <ul className="divide-y text-sm">
                {QUEUES.map((item) => (
                  <li key={item.key}>
                    <Link href={item.href} className="group flex items-center justify-between gap-3 py-2.5 hover:text-emerald">
                      <span>{item.label}</span>
                      <span className="flex items-center gap-2">
                        <span className={`min-w-7 rounded-full px-2 py-0.5 text-center text-xs tabular-nums ${d.queues[item.key] ? "bg-gold/20 text-[#7a5d26]" : "bg-muted text-muted-foreground"}`}>
                          {d.queues[item.key]}
                        </span>
                        <ArrowRight className="size-3.5 opacity-0 transition-opacity group-hover:opacity-100" />
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
            </Panel>
          </div>
          <Panel title="Top stores by sales">
            {d.top_sellers.length === 0 ? (
              <p className="py-6 text-center text-sm text-muted-foreground">No sales in the last 30 days yet.</p>
            ) : (
              <ol className="grid gap-3">
                {d.top_sellers.map((s, i) => (
                  <li key={s.store_name} className="grid grid-cols-[1.5rem_10rem_1fr_auto] items-center gap-3 text-sm">
                    <span className="text-muted-foreground tabular-nums">{i + 1}</span>
                    <span className="truncate">{s.store_name}</span>
                    <span className="h-2 rounded-r-[4px] bg-emerald" style={{ width: `${Math.max(2, (s.sales_paise / topMax) * 100)}%` }} aria-hidden />
                    <span className="tabular-nums">{money(s.sales_paise)}</span>
                  </li>
                ))}
              </ol>
            )}
          </Panel>
        </div>
      )}
    </>
  );
}
