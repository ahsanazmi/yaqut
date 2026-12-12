"use client";

import Link from "next/link";
import { useState } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Undo2 } from "lucide-react";
import { ActionDialog } from "@/components/dashboard/action-dialog";
import { DataTable } from "@/components/dashboard/data-table";
import { EmptyState, ErrorState, FilterTabs, LoadingRows, Pagination, StatusBadge } from "@/components/dashboard/ui";
import { Field } from "@/components/form";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { api } from "@/lib/api/client";
import type { AdminRefund } from "@/lib/admin-types";
import { fmtDateTime, money } from "@/lib/format";
import type { Paged } from "@/lib/types";

const VIEWS = {
  manual: { label: "Manual to pay", query: { status: "pending", manual: true } },
  pending: { label: "In progress", query: { status: "pending", manual: false } },
  failed: { label: "Failed", query: { status: "failed" } },
  processed: { label: "Processed", query: { status: "processed" } },
  all: { label: "All", query: {} },
} as const;
type View = keyof typeof VIEWS;

export function RefundsSection({ canIssue }: { canIssue: boolean }) {
  const qc = useQueryClient();
  const [view, setView] = useState<View>("manual");
  const [page, setPage] = useState(1);
  const q = useQuery({
    queryKey: ["admin", "refunds", view, page],
    queryFn: () => api<Paged<AdminRefund>>("/admin/finance/refunds", { query: { ...VIEWS[view].query, page, page_size: 25 } }),
    placeholderData: keepPreviousData,
  });
  const [paying, setPaying] = useState<AdminRefund | null>(null);
  const mark = useMutation({
    mutationFn: ({ id, reference }: { id: string; reference: string }) => api(`/admin/finance/refunds/${id}/mark-processed`, { method: "POST", body: { reference } }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["admin", "refunds"] });
      qc.invalidateQueries({ queryKey: ["admin", "finance-summary"] });
      toast.success("Refund recorded as paid");
      setPaying(null);
    },
  });
  return (
    <>
      <div className="mb-4">
        <FilterTabs value={view} onChange={(v) => { setView((v || "all") as View); setPage(1); }} options={(Object.keys(VIEWS) as View[]).map((k) => ({ value: k, label: VIEWS[k].label }))} />
      </div>
      {view === "manual" && (
        <p className="mb-4 text-sm text-muted-foreground">
          Cash-on-delivery refunds cannot go back through Razorpay. Pay the customer by bank or UPI transfer, then record the reference here.
        </p>
      )}
      {q.isLoading ? <LoadingRows /> : q.error ? <ErrorState error={q.error} retry={() => q.refetch()} /> : !q.data?.items.length ? (
        <EmptyState icon={Undo2} title="No refunds here" />
      ) : (
        <DataTable
          rows={q.data.items}
          rowKey={(r) => r.id}
          columns={[
            { header: "Created", cell: (r) => <span className="whitespace-nowrap text-muted-foreground">{fmtDateTime(r.created_at)}</span> },
            { header: "Order", cell: (r) => <Link href={`/admin/orders/${r.order_id}`} className="font-medium hover:text-burgundy">{r.order_number}</Link> },
            { header: "Reason", cell: (r) => <>{r.reason}{r.failure_reason && !r.manual && <div className="text-xs text-destructive">{r.failure_reason}</div>}</> },
            { header: "Status", cell: (r) => <><StatusBadge status={r.status} /><div className="mt-1 text-xs text-muted-foreground">{r.manual ? "Manual" : "Razorpay"}</div></> },
            { header: "Reference", cell: (r) => <span className="font-mono text-xs">{r.provider_refund_id ?? "-"}</span> },
            { header: "Amount", align: "right", cell: (r) => money(r.amount_paise) },
            ...(canIssue
              ? [{
                  header: "",
                  align: "right" as const,
                  cell: (r: AdminRefund) => r.manual && r.status === "pending" && (
                    <Button size="sm" onClick={() => { mark.reset(); setPaying(r); }}>Record payment</Button>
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
        title={`Record refund for ${paying?.order_number ?? ""}`}
        description={paying && <>Confirm you have paid {money(paying.amount_paise)} to the customer.</>}
        submitLabel="Mark processed"
        pending={mark.isPending}
        error={mark.error}
        onSubmit={(v) => paying && mark.mutate({ id: paying.id, reference: v.reference.trim() })}
      >
        <Field label="Bank / UPI transaction reference" name="reference">
          <Input id="reference" name="reference" required minLength={4} maxLength={64} className="h-10 bg-white font-mono" />
        </Field>
      </ActionDialog>
    </>
  );
}
