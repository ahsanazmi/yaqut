"use client";

import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { BalancesSection } from "@/components/admin/finance/balances";
import { CommissionSection } from "@/components/admin/finance/commission";
import { PayoutsSection } from "@/components/admin/finance/payouts";
import { RefundsSection } from "@/components/admin/finance/refunds";
import { FilterTabs, PageHeader, StatCard } from "@/components/dashboard/ui";
import { ReportViewer } from "@/components/dashboard/report-viewer";
import { hasPermission, useMe } from "@/hooks/use-auth";
import { api } from "@/lib/api/client";
import type { FinanceSummary } from "@/lib/admin-types";
import { money } from "@/lib/format";

const TABS = ["balances", "payouts", "refunds", "commission", "reports"] as const;
type Tab = (typeof TABS)[number];
const LABELS: Record<Tab, string> = { balances: "Seller balances", payouts: "Payouts", refunds: "Refunds", commission: "Commission", reports: "Reports" };

const ADMIN_REPORTS = [
  { value: "sales-by-day", label: "Sales by day" },
  { value: "sales-by-seller", label: "Sales by seller" },
  { value: "sales-by-category", label: "Sales by category" },
  { value: "order-lines", label: "Order lines (GST detail)" },
  { value: "refunds", label: "Refunds" },
  { value: "seller-balances", label: "Seller balances" },
];

export default function AdminFinancePage() {
  const { data: me } = useMe();
  const initial = useSearchParams().get("tab");
  const [tab, setTab] = useState<Tab>(TABS.includes(initial as Tab) ? (initial as Tab) : "balances");
  const summary = useQuery({ queryKey: ["admin", "finance-summary"], queryFn: () => api<FinanceSummary>("/admin/finance/summary") });
  const can = (p: string) => hasPermission(me, p);
  const tabs = TABS.filter((t) => t !== "reports" || can("reports:export"));
  const s = summary.data;
  return (
    <>
      <PageHeader title="Finance & payouts" description="Seller earnings, payouts, refunds and commission, all from the append-only ledger." />
      <div className="mb-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
        <StatCard label="Sellers: pending" value={s ? money(s.sellers_pending_paise) : "…"} hint="Inside the return window" />
        <StatCard label="Sellers: available" value={s ? money(s.sellers_available_paise) : "…"} hint="Owed, ready to pay" />
        <StatCard label="Payouts in transfer" value={s ? money(s.payouts_processing_paise) : "…"} />
        <StatCard label="Paid out to date" value={s ? money(s.paid_out_paise) : "…"} />
        <StatCard label="Manual refunds due" value={s ? s.manual_refunds_pending : "…"} hint="Cash on delivery orders" />
      </div>
      <div className="mb-5">
        <FilterTabs value={tab} onChange={(v) => setTab((v || "balances") as Tab)} options={tabs.map((t) => ({ value: t, label: LABELS[t] }))} />
      </div>
      {tab === "balances" && <BalancesSection canPay={can("payouts:manage")} />}
      {tab === "payouts" && <PayoutsSection canPay={can("payouts:manage")} />}
      {tab === "refunds" && <RefundsSection canIssue={can("refunds:issue")} />}
      {tab === "commission" && <CommissionSection canManage={can("commissions:manage")} canSettings={can("settings:manage")} />}
      {tab === "reports" && <ReportViewer basePath="/admin/reports" reports={ADMIN_REPORTS} />}
    </>
  );
}
