"use client";

import { useState } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { AlertTriangle, ShoppingBag } from "lucide-react";
import { ActionDialog } from "@/components/dashboard/action-dialog";
import { EmptyState, ErrorState, FilterTabs, LoadingRows, NativeSelect, Pagination, StatusBadge } from "@/components/dashboard/ui";
import { Field } from "@/components/form";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { api } from "@/lib/api/client";
import { fmtDateTime, money } from "@/lib/format";
import type { MarketplaceOrder } from "@/lib/marketplace-types";
import type { Paged } from "@/lib/types";

const CARRIERS = ["Delhivery", "Blue Dart", "DTDC", "Ekart", "India Post", "Xpressbees", "Shadowfax", "Other"];

/** Imported marketplace orders. `manage` enables seller actions (ship, cancel, retry). */
export function MarketplaceOrdersList({ basePath, queryKey, manage, initialStatus = "" }: { basePath: string; queryKey: string; manage?: boolean; initialStatus?: string }) {
  const qc = useQueryClient();
  const [status, setStatus] = useState(initialStatus);
  const [page, setPage] = useState(1);
  const q = useQuery({
    queryKey: [queryKey, "orders", status, page],
    queryFn: () => api<Paged<MarketplaceOrder>>(basePath, { query: { status, page, page_size: 20 } }),
    placeholderData: keepPreviousData,
  });
  const [action, setAction] = useState<{ kind: "ship" | "cancel"; order: MarketplaceOrder } | null>(null);
  const done = (msg: string) => () => {
    qc.invalidateQueries({ queryKey: [queryKey] });
    toast.success(msg);
    setAction(null);
  };
  const ship = useMutation({
    mutationFn: ({ id, ...body }: { id: string; carrier: string; tracking_number: string }) => api(`${basePath}/${id}/ship`, { method: "POST", body }),
    onSuccess: done("Shipment confirmed on the marketplace"),
  });
  const cancel = useMutation({
    mutationFn: ({ id, reason }: { id: string; reason: string }) => api(`${basePath}/${id}/cancel`, { method: "POST", body: { reason } }),
    onSuccess: done("Order cancelled on the marketplace"),
  });
  const retry = useMutation({
    mutationFn: (id: string) => api<MarketplaceOrder>(`${basePath}/${id}/retry`, { method: "POST" }),
    onSuccess: (o) => {
      qc.invalidateQueries({ queryKey: [queryKey] });
      if (o.status === "conflict") toast.error("Still not enough stock. Restock the item, or cancel the order.");
      else toast.success("Stock reserved. The order is ready to ship.");
    },
    onError: (e) => toast.error(e.message),
  });

  return (
    <>
      <div className="mb-4">
        <FilterTabs
          value={status}
          onChange={(v) => { setStatus(v); setPage(1); }}
          options={[{ value: "", label: "All" }, { value: "conflict", label: "Needs action" }, { value: "acknowledged", label: "To ship" }, { value: "shipped", label: "Shipped" }, { value: "cancelled", label: "Cancelled" }]}
        />
      </div>
      {q.isLoading ? <LoadingRows /> : q.error ? <ErrorState error={q.error} retry={() => q.refetch()} /> : !q.data?.items.length ? (
        <EmptyState icon={ShoppingBag} title="No marketplace orders" description="Orders placed on connected marketplaces are imported every few minutes." />
      ) : (
        <div className="grid gap-3">
          {q.data.items.map((o) => (
            <article key={o.id} className={`rounded-lg border bg-card p-4 ${o.status === "conflict" ? "border-destructive/40" : ""}`}>
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <p className="font-medium">{o.account_name} · <span className="font-mono text-sm">{o.external_order_id}</span></p>
                  <p className="text-xs text-muted-foreground">
                    {fmtDateTime(o.placed_at ?? o.created_at)}{o.buyer_name && ` · ${o.buyer_name}`}{o.ship_city && ` · ${o.ship_city}, ${o.ship_state}`}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <span className="text-sm tabular-nums">{money(o.total_paise)}</span>
                  <StatusBadge status={o.status} />
                </div>
              </div>
              <ul className="mt-3 grid gap-1 text-sm">
                {o.items.map((i) => (
                  <li key={i.id} className="flex justify-between gap-3">
                    <span>{i.quantity} × {i.title} <span className="font-mono text-xs text-muted-foreground">{i.external_sku}</span></span>
                    <span className="tabular-nums text-muted-foreground">{money(i.unit_price_paise * i.quantity)}</span>
                  </li>
                ))}
              </ul>
              {o.conflict_reason && o.status === "conflict" && (
                <p className="mt-3 flex items-start gap-2 rounded-md bg-destructive/5 p-2 text-sm text-destructive">
                  <AlertTriangle className="mt-0.5 size-4 shrink-0" /> {o.conflict_reason}
                </p>
              )}
              {o.tracking_number && <p className="mt-2 text-sm text-muted-foreground">Shipped via {o.carrier}: <span className="font-mono">{o.tracking_number}</span></p>}
              {o.resolution_note && o.status !== "conflict" && <p className="mt-2 text-xs text-muted-foreground">{o.resolution_note}</p>}
              {manage && (
                <div className="mt-3 flex flex-wrap gap-2">
                  {o.status === "conflict" && <Button size="sm" disabled={retry.isPending} onClick={() => retry.mutate(o.id)}>Retry stock reservation</Button>}
                  {(o.status === "imported" || o.status === "acknowledged") && <Button size="sm" onClick={() => { ship.reset(); setAction({ kind: "ship", order: o }); }}>Mark shipped</Button>}
                  {!["shipped", "cancelled"].includes(o.status) && <Button size="sm" variant="ghost" onClick={() => { cancel.reset(); setAction({ kind: "cancel", order: o }); }}>Cancel on marketplace</Button>}
                </div>
              )}
            </article>
          ))}
        </div>
      )}
      {q.data && <Pagination page={page} pageSize={20} total={q.data.total} onPage={setPage} />}
      <ActionDialog
        open={action?.kind === "ship"}
        onOpenChange={(v) => !v && setAction(null)}
        title="Confirm shipment"
        description="The tracking number is sent to the marketplace, which notifies the buyer."
        submitLabel="Confirm shipment"
        pending={ship.isPending}
        error={ship.error}
        onSubmit={(v) => action && ship.mutate({ id: action.order.id, carrier: v.carrier, tracking_number: v.tracking_number.trim() })}
      >
        <Field label="Carrier" name="carrier">
          <NativeSelect id="carrier" name="carrier" required defaultValue="">
            <option value="" disabled>Choose…</option>
            {CARRIERS.map((c) => <option key={c} value={c}>{c}</option>)}
          </NativeSelect>
        </Field>
        <Field label="Tracking / AWB number" name="tracking_number">
          <Input id="tracking_number" name="tracking_number" required minLength={4} maxLength={80} pattern="[A-Za-z0-9\-]+" className="h-10 bg-white font-mono" />
        </Field>
      </ActionDialog>
      <ActionDialog
        open={action?.kind === "cancel"}
        onOpenChange={(v) => !v && setAction(null)}
        title="Cancel this order on the marketplace?"
        description="The marketplace refunds the buyer. Any stock taken for this order goes back on the shelf."
        submitLabel="Cancel order"
        destructive
        pending={cancel.isPending}
        error={cancel.error}
        onSubmit={(v) => action && cancel.mutate({ id: action.order.id, reason: v.reason })}
      >
        <Field label="Reason" name="reason">
          <Textarea id="reason" name="reason" required minLength={3} maxLength={255} className="bg-white" defaultValue={action?.order.status === "conflict" ? "Out of stock" : ""} />
        </Field>
      </ActionDialog>
    </>
  );
}
