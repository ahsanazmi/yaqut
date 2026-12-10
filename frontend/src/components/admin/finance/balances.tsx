"use client";

import { useState } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Wallet } from "lucide-react";
import { ActionDialog } from "@/components/dashboard/action-dialog";
import { DataTable } from "@/components/dashboard/data-table";
import { EmptyState, ErrorState, FilterTabs, LoadingRows, Pagination } from "@/components/dashboard/ui";
import { Field } from "@/components/form";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { api } from "@/lib/api/client";
import type { SellerBalance } from "@/lib/admin-types";
import { money, paiseToRupees, rupeesToPaise } from "@/lib/format";
import type { Paged } from "@/lib/types";

export function BalancesSection({ canPay }: { canPay: boolean }) {
  const qc = useQueryClient();
  const [eligible, setEligible] = useState<"1" | "">("1");
  const [page, setPage] = useState(1);
  const q = useQuery({
    queryKey: ["admin", "balances", eligible, page],
    queryFn: () => api<Paged<SellerBalance> & { min_payout_paise: number }>("/admin/finance/balances", { query: { eligible: !!eligible, page, page_size: 25 } }),
    placeholderData: keepPreviousData,
  });
  const [paying, setPaying] = useState<SellerBalance | null>(null);
  const create = useMutation({
    mutationFn: (body: { seller_id: string; amount_paise: number }) => api("/admin/finance/payouts", { method: "POST", body }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["admin", "balances"] });
      qc.invalidateQueries({ queryKey: ["admin", "payouts"] });
      qc.invalidateQueries({ queryKey: ["admin", "finance-summary"] });
      toast.success("Payout created. Record the bank reference once transferred.");
      setPaying(null);
    },
  });
  return (
    <>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <FilterTabs value={eligible} onChange={(v) => { setEligible(v); setPage(1); }} options={[{ value: "1", label: "Ready for payout" }, { value: "", label: "All sellers" }]} />
        {q.data && <p className="text-xs text-muted-foreground">Minimum payout {money(q.data.min_payout_paise)}</p>}
      </div>
      {q.isLoading ? <LoadingRows /> : q.error ? <ErrorState error={q.error} retry={() => q.refetch()} /> : !q.data?.items.length ? (
        <EmptyState icon={Wallet} title={eligible ? "No sellers due a payout" : "No seller wallets yet"} description="Earnings become available once the return window after delivery has passed." />
      ) : (
        <DataTable
          rows={q.data.items}
          rowKey={(b) => b.seller_id}
          columns={[
            { header: "Store", cell: (b) => <>{b.store_name}<div className="text-xs text-muted-foreground">{b.legal_name}</div></> },
            { header: "Pending", align: "right", cell: (b) => money(b.pending_paise) },
            { header: "Available", align: "right", cell: (b) => <span className="font-medium">{money(b.available_paise)}</span> },
            { header: "Lifetime credited", align: "right", cell: (b) => money(b.lifetime_earned_paise) },
            { header: "Paid out", align: "right", cell: (b) => money(b.lifetime_paid_paise) },
            ...(canPay
              ? [{
                  header: "",
                  align: "right" as const,
                  cell: (b: SellerBalance) => (
                    <Button size="sm" variant="outline" disabled={b.available_paise <= 0} onClick={() => { create.reset(); setPaying(b); }}>
                      Create payout
                    </Button>
                  ),
                }]
              : []),
          ]}
        />
      )}
      {q.data && <Pagination page={page} pageSize={25} total={q.data.total} onPage={setPage} />}
      <ActionDialog
        open={!!paying}
        onOpenChange={(v) => !v && setPaying(null)}
        title={`Pay ${paying?.store_name ?? "seller"}`}
        description="The amount moves out of the seller's available balance into a processing payout. Transfer it from the bank, then record the UTR."
        submitLabel="Create payout"
        pending={create.isPending}
        error={create.error}
        onSubmit={(v) => paying && create.mutate({ seller_id: paying.seller_id, amount_paise: rupeesToPaise(v.amount) })}
      >
        {paying && (
          <Field label="Amount (₹)" name="amount" hint={`Available: ${money(paying.available_paise)}`}>
            <Input id="amount" name="amount" type="number" step="0.01" min="1" max={paying.available_paise / 100} defaultValue={paiseToRupees(paying.available_paise)} required className="h-10 bg-white" />
          </Field>
        )}
      </ActionDialog>
    </>
  );
}
