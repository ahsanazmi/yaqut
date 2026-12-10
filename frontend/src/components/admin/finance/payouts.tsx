"use client";

import { useState } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Landmark } from "lucide-react";
import { ActionDialog } from "@/components/dashboard/action-dialog";
import { DataTable } from "@/components/dashboard/data-table";
import { EmptyState, ErrorState, FilterTabs, LoadingRows, Pagination, StatusBadge } from "@/components/dashboard/ui";
import { Field } from "@/components/form";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { api } from "@/lib/api/client";
import type { Payout } from "@/lib/admin-types";
import { fmtDateTime, money } from "@/lib/format";
import type { Paged } from "@/lib/types";

export function PayoutsSection({ canPay }: { canPay: boolean }) {
  const qc = useQueryClient();
  const [status, setStatus] = useState("processing");
  const [page, setPage] = useState(1);
  const q = useQuery({
    queryKey: ["admin", "payouts", status, page],
    queryFn: () => api<Paged<Payout>>("/admin/finance/payouts", { query: { status, page, page_size: 25 } }),
    placeholderData: keepPreviousData,
  });
  const [action, setAction] = useState<{ kind: "paid" | "cancel"; payout: Payout } | null>(null);
  const refresh = (msg: string) => {
    qc.invalidateQueries({ queryKey: ["admin", "payouts"] });
    qc.invalidateQueries({ queryKey: ["admin", "balances"] });
    qc.invalidateQueries({ queryKey: ["admin", "finance-summary"] });
    toast.success(msg);
    setAction(null);
  };
  const markPaid = useMutation({
    mutationFn: ({ id, utr }: { id: string; utr: string }) => api(`/admin/finance/payouts/${id}/paid`, { method: "POST", body: { utr } }),
    onSuccess: () => refresh("Payout marked as paid; the seller has been notified"),
  });
  const cancel = useMutation({
    mutationFn: ({ id, ...body }: { id: string; reason: string; failed: boolean }) => api(`/admin/finance/payouts/${id}/cancel`, { method: "POST", body }),
    onSuccess: () => refresh("Payout cancelled; the amount is back in the seller's available balance"),
  });

  return (
    <>
      <div className="mb-4">
        <FilterTabs
          value={status}
          onChange={(v) => { setStatus(v); setPage(1); }}
          options={[{ value: "processing", label: "To transfer" }, { value: "paid", label: "Paid" }, { value: "failed", label: "Failed" }, { value: "cancelled", label: "Cancelled" }, { value: "", label: "All" }]}
        />
      </div>
      {q.isLoading ? <LoadingRows /> : q.error ? <ErrorState error={q.error} retry={() => q.refetch()} /> : !q.data?.items.length ? (
        <EmptyState icon={Landmark} title="No payouts here" description="Create payouts from the Seller balances tab." />
      ) : (
        <DataTable
          rows={q.data.items}
          rowKey={(p) => p.id}
          columns={[
            { header: "Payout", cell: (p) => <><span className="font-medium">{p.payout_number}</span><div className="text-xs text-muted-foreground">{fmtDateTime(p.created_at)}</div></> },
            { header: "Store", cell: (p) => p.store_name ?? "-" },
            {
              header: "Bank account",
              cell: (p) => p.account ? <span className="text-xs">{p.account.holder}<br />{p.account.bank} ••{p.account.last4} · {p.account.ifsc}</span> : "-",
            },
            { header: "Status", cell: (p) => <><StatusBadge status={p.status} />{p.utr && <div className="mt-1 font-mono text-xs">UTR {p.utr}</div>}{p.note && <div className="mt-1 text-xs text-muted-foreground">{p.note}</div>}</> },
            { header: "Amount", align: "right", cell: (p) => <span className="font-medium">{money(p.amount_paise)}</span> },
            ...(canPay
              ? [{
                  header: "",
                  align: "right" as const,
                  cell: (p: Payout) => p.status === "processing" && (
                    <div className="flex justify-end gap-2">
                      <Button size="sm" onClick={() => { markPaid.reset(); setAction({ kind: "paid", payout: p }); }}>Mark paid</Button>
                      <Button size="sm" variant="ghost" onClick={() => { cancel.reset(); setAction({ kind: "cancel", payout: p }); }}>Cancel</Button>
                    </div>
                  ),
                }]
              : []),
          ]}
        />
      )}
      {q.data && <Pagination page={page} pageSize={25} total={q.data.total} onPage={setPage} />}

      <ActionDialog
        open={action?.kind === "paid"}
        onOpenChange={(v) => !v && setAction(null)}
        title={`Record transfer for ${action?.payout.payout_number ?? ""}`}
        description={action && <>Confirm you have sent {money(action.payout.amount_paise)} to {action.payout.account?.holder}. The seller is emailed the reference.</>}
        submitLabel="Mark as paid"
        pending={markPaid.isPending}
        error={markPaid.error}
        onSubmit={(v) => action && markPaid.mutate({ id: action.payout.id, utr: v.utr.trim() })}
      >
        <Field label="Bank UTR / transaction reference" name="utr">
          <Input id="utr" name="utr" required minLength={6} maxLength={40} pattern="[A-Za-z0-9]+" title="Letters and digits only" className="h-10 bg-white font-mono" />
        </Field>
      </ActionDialog>
      <ActionDialog
        open={action?.kind === "cancel"}
        onOpenChange={(v) => !v && setAction(null)}
        title={`Cancel ${action?.payout.payout_number ?? "payout"}?`}
        description="The amount is credited back to the seller's available balance."
        submitLabel="Cancel payout"
        destructive
        pending={cancel.isPending}
        error={cancel.error}
        onSubmit={(v) => action && cancel.mutate({ id: action.payout.id, reason: v.reason, failed: v.failed === "on" })}
      >
        <Field label="Reason" name="reason">
          <Textarea id="reason" name="reason" required minLength={3} maxLength={300} className="bg-white" />
        </Field>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" name="failed" /> The bank rejected the transfer (mark as failed)
        </label>
      </ActionDialog>
    </>
  );
}
