"use client";

import Image from "next/image";
import Link from "next/link";
import { useState } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { RotateCcw } from "lucide-react";
import { EmptyState, ErrorState, FilterTabs, LoadingRows, PageHeader, Pagination, StatusBadge } from "@/components/dashboard/ui";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/textarea";
import { api, ApiError } from "@/lib/api/client";
import { fmtDate, money } from "@/lib/format";
import { RETURN_REASONS, type Paged, type ReturnRequest } from "@/lib/types";

type Tab = "open" | "refunded" | "rejected";

export default function AdminReturnsPage() {
  const qc = useQueryClient();
  const [tab, setTab] = useState<Tab | "">("open");
  const [page, setPage] = useState(1);
  const [rejecting, setRejecting] = useState<ReturnRequest | null>(null);
  const [receiving, setReceiving] = useState<ReturnRequest | null>(null);
  const [note, setNote] = useState("");
  const list = useQuery({
    queryKey: ["admin", "returns", tab, page],
    queryFn: () => api<Paged<ReturnRequest>>("/admin/returns", { query: { status: tab, page, page_size: 20 } }),
    placeholderData: keepPreviousData,
  });
  const done = (msg: string) => {
    qc.invalidateQueries({ queryKey: ["admin", "returns"] });
    qc.invalidateQueries({ queryKey: ["admin", "dashboard"] });
    qc.invalidateQueries({ queryKey: ["admin", "inventory"] });
    setRejecting(null); setReceiving(null); setNote("");
    toast.success(msg);
  };
  const onError = (e: unknown) => toast.error(e instanceof ApiError ? e.message : "Something went wrong");
  const decide = useMutation({
    mutationFn: ({ id, approve, note }: { id: string; approve: boolean; note?: string }) =>
      api(`/admin/returns/${id}/decision`, { method: "POST", body: { approve, note: note || null } }),
    onSuccess: (_, v) => done(v.approve ? "Return approved: the customer will send it back" : "Return declined"),
    onError,
  });
  const receive = useMutation({
    mutationFn: ({ id, restock }: { id: string; restock: boolean }) =>
      api(`/admin/returns/${id}/receive`, { method: "POST", body: { restock } }),
    onSuccess: () => done("Return received and customer refunded"),
    onError,
  });

  return (
    <>
      <PageHeader title="Returns" description="Review return requests, then refund once the item is back at YAQUT. You decide each time whether it can be sold again." />
      <div className="mb-4">
        <FilterTabs<Tab> value={tab} onChange={(v) => { setTab(v); setPage(1); }}
          options={[{ value: "open", label: "Open" }, { value: "refunded", label: "Refunded" }, { value: "rejected", label: "Declined" }, { value: "", label: "All" }]} />
      </div>
      {list.isLoading ? <LoadingRows /> : list.error ? <ErrorState error={list.error} retry={() => list.refetch()} /> : !list.data?.items.length ? (
        <EmptyState icon={RotateCcw} title="No returns here" description="Customers can request a return within the return window after delivery." />
      ) : (
        <ul className="grid gap-3">
          {list.data.items.map((r) => (
            <li key={r.id} className="flex flex-wrap items-start gap-4 rounded-lg border bg-card p-4">
              <div className="relative size-14 shrink-0 overflow-hidden rounded bg-muted">
                {r.image_url && <Image src={r.image_url} alt="" fill sizes="56px" className="object-cover" unoptimized />}
              </div>
              <div className="min-w-0 flex-1 text-sm">
                <p className="font-medium">{r.quantity} × {r.product_title}</p>
                <p className="text-muted-foreground">
                  <Link href={`/admin/orders/${r.order_id}`} className="hover:underline">{r.order_number}</Link> · requested {fmtDate(r.created_at)} · refund {money(r.refund_amount_paise)}
                </p>
                <p className="mt-1"><span className="font-medium">{RETURN_REASONS[r.reason]}</span>{r.details && <span className="text-muted-foreground"> · “{r.details}”</span>}</p>
                {r.staff_note && <p className="mt-1 text-muted-foreground">Note to customer: {r.staff_note}</p>}
                {r.restock !== null && <p className="mt-1 text-xs text-muted-foreground">{r.restock ? "Returned to sellable stock" : "Not restocked"}</p>}
              </div>
              <div className="flex flex-col items-end gap-2">
                <StatusBadge status={r.status} />
                {r.status === "requested" && (
                  <div className="flex gap-2">
                    <Button size="sm" variant="outline" onClick={() => setRejecting(r)}>Decline</Button>
                    <Button size="sm" disabled={decide.isPending} onClick={() => decide.mutate({ id: r.id, approve: true })}>Approve</Button>
                  </div>
                )}
                {(r.status === "approved" || r.status === "received") && <Button size="sm" onClick={() => setReceiving(r)}>Item received</Button>}
              </div>
            </li>
          ))}
        </ul>
      )}
      {list.data && <Pagination page={page} pageSize={20} total={list.data.total} onPage={setPage} />}

      <Dialog open={!!rejecting} onOpenChange={(v) => !v && setRejecting(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Decline this return?</DialogTitle>
            <DialogDescription>Explain why, for example that the piece was personalised. The customer will see this note.</DialogDescription>
          </DialogHeader>
          <Textarea value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} />
          <DialogFooter>
            <Button variant="outline" onClick={() => setRejecting(null)}>Back</Button>
            <Button variant="destructive" disabled={note.trim().length < 3 || decide.isPending} onClick={() => decide.mutate({ id: rejecting!.id, approve: false, note: note.trim() })}>Decline return</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={!!receiving} onOpenChange={(v) => !v && setReceiving(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Item received?</DialogTitle>
            <DialogDescription>
              The customer is refunded {receiving && money(receiving.refund_amount_paise)}. Inspect the piece first: only restock it if it is in
              sellable condition. Damaged items stay out of stock.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" disabled={receive.isPending} onClick={() => receive.mutate({ id: receiving!.id, restock: false })}>Refund, don&apos;t restock</Button>
            <Button disabled={receive.isPending} onClick={() => receive.mutate({ id: receiving!.id, restock: true })}>Refund & restock</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
