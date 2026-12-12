"use client";

import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { RefundsSection } from "@/components/admin/finance/refunds";
import { FilterTabs, PageHeader, StatCard } from "@/components/dashboard/ui";
import { ReportViewer } from "@/components/dashboard/report-viewer";
import { hasPermission, useMe } from "@/hooks/use-auth";
import { api } from "@/lib/api/client";
import type { FinanceSummary } from "@/lib/admin-types";
import { money } from "@/lib/format";

const TABS = ["refunds", "reports"] as const;
type Tab = (typeof TABS)[number];
const LABELS: Record<Tab, string> = { refunds: "Refunds", reports: "Reports" };

const ADMIN_REPORTS = [
  { value: "sales-by-day", label: "Sales by day" },
  { value: "sales-by-product", label: "Sales by product" },
  { value: "sales-by-category", label: "Sales by category" },
  { value: "order-lines", label: "Order lines (GST detail)" },
  { value: "refunds", label: "Refunds" },
  { value: "stock-on-hand", label: "Stock on hand" },
];

export default function AdminFinancePage() {
  const { data: me } = useMe();
  const initial = useSearchParams().get("tab");
  const [tab, setTab] = useState<Tab>(TABS.includes(initial as Tab) ? (initial as Tab) : "refunds");
  const summary = useQuery({ queryKey: ["admin", "finance-summary"], queryFn: () => api<FinanceSummary>("/admin/finance/summary") });
  const can = (p: string) => hasPermission(me, p);
  const tabs = TABS.filter((t) => t !== "reports" || can("reports:export"));
  const s = summary.data;
  return (
    <>
      <PageHeader
        title="Finance & reports"
        description="Sales are order totals including GST, net of refunds. Cost and margin reporting arrives with purchasing in a later phase."
      />
      <div className="mb-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        <StatCard label="Net sales, 30 days" value={s ? money(s.last_30_days.net_sales_paise) : "…"} hint={s ? `${s.last_30_days.orders} orders` : undefined} />
        <StatCard label="Refunded, 30 days" value={s ? money(s.last_30_days.refunds_paise) : "…"} />
        <StatCard label="Net sales, all time" value={s ? money(s.all_time.net_sales_paise) : "…"} hint={s ? `${s.all_time.orders} orders` : undefined} />
        <StatCard label="COD still to collect" value={s ? money(s.cod_to_collect_paise) : "…"} hint="Open cash-on-delivery orders" />
        <StatCard
          label="Refunds needing action"
          value={s ? s.manual_refunds_pending + s.failed_refunds : "…"}
          hint={s ? `${s.manual_refunds_pending} manual · ${s.failed_refunds} failed` : undefined}
        />
      </div>
      <div className="mb-5">
        <FilterTabs value={tab} onChange={(v) => setTab((v || "refunds") as Tab)} options={tabs.map((t) => ({ value: t, label: LABELS[t] }))} />
      </div>
      {tab === "refunds" && <RefundsSection canIssue={can("refunds:issue")} />}
      {tab === "reports" && <ReportViewer basePath="/admin/reports" reports={ADMIN_REPORTS} />}
    </>
  );
}
