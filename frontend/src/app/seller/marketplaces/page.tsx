"use client";

import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { JobsTable } from "@/components/marketplace/jobs-table";
import { MarketplaceOrdersList } from "@/components/marketplace/orders-list";
import { SellerAccounts } from "@/components/marketplace/seller-accounts";
import { SellerListings } from "@/components/marketplace/seller-listings";
import { ErrorState, FilterTabs, LoadingRows, PageHeader } from "@/components/dashboard/ui";
import { api } from "@/lib/api/client";
import type { MarketplaceAccount, MarketplaceInfo } from "@/lib/marketplace-types";

type Overview = { marketplaces: MarketplaceInfo[]; accounts: MarketplaceAccount[]; open_conflicts: number; live_publishing: boolean };
const TABS = ["accounts", "listings", "orders", "activity"] as const;
type Tab = (typeof TABS)[number];

export default function SellerMarketplacesPage() {
  const initial = useSearchParams().get("tab");
  const [tab, setTab] = useState<Tab>(TABS.includes(initial as Tab) ? (initial as Tab) : "accounts");
  const q = useQuery({ queryKey: ["seller-mkt", "overview"], queryFn: () => api<Overview>("/seller/marketplaces") });
  return (
    <>
      <PageHeader
        title="Marketplaces"
        description="List your pieces on other marketplaces from one inventory. Every sale anywhere updates stock everywhere."
      />
      {q.isLoading ? <LoadingRows rows={4} /> : q.error || !q.data ? <ErrorState error={q.error} retry={() => q.refetch()} /> : (
        <>
          <div className="mb-5">
            <FilterTabs
              value={tab}
              onChange={(v) => setTab((v || "accounts") as Tab)}
              options={[
                { value: "accounts", label: "Accounts" },
                { value: "listings", label: "Listings" },
                { value: "orders", label: q.data.open_conflicts ? `Orders (${q.data.open_conflicts} need action)` : "Orders" },
                { value: "activity", label: "Sync activity" },
              ]}
            />
          </div>
          {tab === "accounts" && <SellerAccounts marketplaces={q.data.marketplaces} accounts={q.data.accounts} />}
          {tab === "listings" && <SellerListings accounts={q.data.accounts} />}
          {tab === "orders" && <MarketplaceOrdersList basePath="/seller/marketplaces/orders" queryKey="seller-mkt" manage initialStatus={q.data.open_conflicts ? "conflict" : ""} />}
          {tab === "activity" && <JobsTable basePath="/seller/marketplaces/jobs" queryKey="seller-mkt" />}
        </>
      )}
    </>
  );
}
