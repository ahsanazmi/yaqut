"use client";

import Image from "next/image";
import Link from "next/link";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { RotateCcw } from "lucide-react";
import { EmptyState, ErrorState, LoadingRows, Pagination, StatusBadge } from "@/components/dashboard/ui";
import { api, ApiError } from "@/lib/api/client";
import { fmtDate, money } from "@/lib/format";
import { RETURN_REASONS, type Paged, type ReturnRequest } from "@/lib/types";

const NEXT_STEP: Record<string, string> = {
  requested: "We're reviewing your request.",
  approved: "Approved: please send the item back to us. You'll be refunded once it arrives and has been checked.",
  rejected: "We couldn't accept this return.",
  refunded: "Refunded to your original payment method (cash-on-delivery refunds are paid by bank transfer).",
  cancelled: "You withdrew this request.",
};

export default function ReturnsPage() {
  const qc = useQueryClient();
  const [page, setPage] = useState(1);
  const q = useQuery({
    queryKey: ["returns", page],
    queryFn: () => api<Paged<ReturnRequest>>("/account/returns", { query: { page, page_size: 10 } }),
  });
  const withdraw = useMutation({
    mutationFn: (id: string) => api(`/account/returns/${id}/cancel`, { method: "POST" }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["returns"] }); toast.success("Return request withdrawn"); },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Could not withdraw"),
  });
  return (
    <div>
      <h1 className="display mb-6 text-4xl">Returns</h1>
      {q.isLoading ? <LoadingRows rows={3} /> : q.isError ? <ErrorState error={q.error} retry={() => q.refetch()} /> : !q.data?.items.length ? (
        <EmptyState icon={RotateCcw} title="No returns" description="You can request a return from an order page within the return window after delivery." />
      ) : (
        <>
          <ul className="grid gap-3">
            {q.data.items.map((r) => (
              <li key={r.id} className="flex gap-4 border bg-card p-4 text-sm">
                <div className="relative aspect-[4/5] w-14 shrink-0 overflow-hidden bg-muted">
                  {r.image_url && <Image src={r.image_url} alt="" fill sizes="56px" className="object-cover" unoptimized />}
                </div>
                <div className="min-w-0 flex-1">
                  <p className="font-medium">{r.quantity} × {r.product_title}</p>
                  <p className="text-muted-foreground">
                    <Link href={`/account/orders/${r.order_number}`} className="hover:underline">{r.order_number}</Link> · {RETURN_REASONS[r.reason]} · {fmtDate(r.created_at)}
                  </p>
                  <p className="mt-1">{NEXT_STEP[r.status]}</p>
                  {r.staff_note && <p className="text-muted-foreground">YAQUT: “{r.staff_note}”</p>}
                </div>
                <div className="flex flex-col items-end gap-2">
                  <StatusBadge status={r.status} />
                  <span className="tabular-nums">{money(r.refund_amount_paise)}</span>
                  {r.status === "requested" && (
                    <button className="text-xs text-muted-foreground hover:text-destructive" disabled={withdraw.isPending} onClick={() => withdraw.mutate(r.id)}>Withdraw</button>
                  )}
                </div>
              </li>
            ))}
          </ul>
          <Pagination page={page} pageSize={10} total={q.data.total} onPage={setPage} />
        </>
      )}
    </div>
  );
}
