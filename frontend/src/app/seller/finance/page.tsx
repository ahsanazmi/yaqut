"use client";

import Link from "next/link";
import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Wallet } from "lucide-react";
import { EmptyState, ErrorState, FilterTabs, LoadingRows, PageHeader, Pagination, StatCard } from "@/components/dashboard/ui";
import { api } from "@/lib/api/client";
import { fmtDateTime, money, titleCase } from "@/lib/format";
import type { Paged, WalletBalances, WalletTx } from "@/lib/types";

export default function SellerFinancePage() {
  const [bucket, setBucket] = useState<"pending" | "available" | "">("");
  const [page, setPage] = useState(1);
  const w = useQuery({ queryKey: ["seller", "wallet"], queryFn: () => api<WalletBalances & { return_window_days: number }>("/seller/finance/wallet") });
  const tx = useQuery({
    queryKey: ["seller", "wallet-tx", bucket, page],
    queryFn: () => api<Paged<WalletTx>>("/seller/finance/transactions", { query: { bucket, page, page_size: 25 } }),
    placeholderData: keepPreviousData,
  });
  return (
    <>
      <PageHeader title="Earnings & payouts" description="Every rupee in and out of your seller balance." />
      {w.isLoading ? <LoadingRows rows={2} /> : w.data && (
        <div className="mb-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <StatCard label="Available" value={money(w.data.available_paise)} hint="Ready for your next payout" />
          <StatCard label="Pending" value={money(w.data.pending_paise)} hint={`Released ${w.data.return_window_days} days after delivery`} />
          <StatCard label="Lifetime sales credited" value={money(w.data.lifetime_earned_paise)} />
          <StatCard label="Paid out" value={money(w.data.lifetime_paid_paise)} />
        </div>
      )}
      <div className="mb-4 flex items-center justify-between">
        <h2 className="text-base font-medium">Ledger</h2>
        <FilterTabs value={bucket} onChange={(v) => { setBucket(v); setPage(1); }}
          options={[{ value: "", label: "All" }, { value: "pending", label: "Pending" }, { value: "available", label: "Available" }]} />
      </div>
      {tx.isLoading ? <LoadingRows /> : tx.error ? <ErrorState error={tx.error} retry={() => tx.refetch()} /> : !tx.data?.items.length ? (
        <EmptyState icon={Wallet} title="No transactions yet" description="Sales are credited when an order is paid (or delivered, for cash on delivery)." />
      ) : (
        <div className="overflow-x-auto rounded-lg border bg-card">
          <table className="w-full text-sm">
            <thead className="border-b bg-paper text-left text-xs text-muted-foreground">
              <tr><th className="p-3 font-medium">Date</th><th className="p-3 font-medium">Entry</th><th className="p-3 font-medium">Order</th><th className="p-3 font-medium">Balance</th><th className="p-3 text-right font-medium">Amount</th><th className="p-3 text-right font-medium">Balance after</th></tr>
            </thead>
            <tbody className="divide-y">
              {tx.data.items.map((t) => (
                <tr key={t.id}>
                  <td className="p-3 whitespace-nowrap text-muted-foreground">{fmtDateTime(t.created_at)}</td>
                  <td className="p-3">{t.description ?? titleCase(t.type)}</td>
                  <td className="p-3">{t.seller_order_id ? <Link href={`/seller/orders/${t.seller_order_id}`} className="hover:text-emerald">{t.sub_order_number}</Link> : "-"}</td>
                  <td className="p-3 text-muted-foreground">{titleCase(t.bucket)}</td>
                  <td className={`p-3 text-right tabular-nums ${t.amount_paise < 0 ? "text-destructive" : "text-emerald"}`}>{t.amount_paise > 0 ? "+" : "−"}{money(Math.abs(t.amount_paise))}</td>
                  <td className="p-3 text-right tabular-nums text-muted-foreground">{money(t.balance_after_paise)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {tx.data && <Pagination page={page} pageSize={25} total={tx.data.total} onPage={setPage} />}
    </>
  );
}
