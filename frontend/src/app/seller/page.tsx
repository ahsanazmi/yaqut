"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, ArrowRight, PackageCheck, RotateCcw, Truck } from "lucide-react";
import { DailySalesChart } from "@/components/seller/daily-sales-chart";
import { ErrorState, LoadingRows, PageHeader, Panel, StatCard } from "@/components/dashboard/ui";
import { api } from "@/lib/api/client";
import { money } from "@/lib/format";
import type { SellerDashboard } from "@/lib/types";

export default function SellerDashboardPage() {
  const q = useQuery({ queryKey: ["seller", "dashboard"], queryFn: () => api<SellerDashboard>("/seller/dashboard") });
  if (q.isLoading) return <LoadingRows rows={6} />;
  if (q.isError || !q.data) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const d = q.data;
  const tasks = [
    { n: d.to_accept, label: "to accept", href: "/seller/orders?tab=new", icon: PackageCheck },
    { n: d.to_ship, label: "to ship", href: "/seller/orders?tab=to_ship", icon: Truck },
    { n: d.open_returns, label: "open returns", href: "/seller/returns", icon: RotateCcw },
    { n: d.low_stock, label: "low on stock", href: "/seller/inventory", icon: AlertTriangle },
  ];
  return (
    <>
      <PageHeader title="Dashboard" description="What needs your attention today." />
      <div className="mb-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {tasks.map((t) => (
          <Link key={t.label} href={t.href} className="group flex items-center gap-3 rounded-lg border bg-card p-4 transition-colors hover:border-ink/30">
            <t.icon className={t.n ? "size-5 text-gold" : "size-5 text-muted-foreground"} />
            <span className="text-sm"><span className="text-2xl font-medium tabular-nums">{t.n}</span> {t.label}</span>
            <ArrowRight className="ml-auto size-4 text-muted-foreground opacity-0 transition-opacity group-hover:opacity-100" />
          </Link>
        ))}
      </div>
      <div className="grid gap-6 lg:grid-cols-[1fr_320px]">
        <Panel>
          <DailySalesChart data={d.daily_sales} />
        </Panel>
        <div className="grid h-fit gap-3">
          <StatCard label="Sales · 30 days" value={money(d.sales_30d_paise)} hint={`${d.orders_30d} order${d.orders_30d === 1 ? "" : "s"}, after refunds`} />
          <StatCard label="Available to pay out" value={money(d.wallet.available_paise)} hint="Cleared after the return window" />
          <StatCard label="Pending" value={money(d.wallet.pending_paise)} hint={<Link href="/seller/finance" className="text-emerald hover:underline">View earnings →</Link>} />
        </div>
      </div>
    </>
  );
}
