"use client";

import Image from "next/image";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ArrowLeft, CheckCircle2, Clock, CreditCard, RotateCcw, Truck } from "lucide-react";
import { ErrorState, LoadingRows, StatusBadge } from "@/components/dashboard/ui";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/textarea";
import { NativeSelect } from "@/components/dashboard/ui";
import { usePayOrder } from "@/hooks/use-orders";
import { AskYaqutButton } from "@/components/messaging/ask-yaqut";
import { api, ApiError } from "@/lib/api/client";
import { fmtDateTime, money, titleCase } from "@/lib/format";
import { RETURN_REASONS, type Order, type OrderItem } from "@/lib/types";
import { fmtDate } from "@/lib/format";

const STEPS = ["confirmed", "processing", "packed", "shipped", "out_for_delivery", "delivered"] as const;
const STEP_LABEL: Record<(typeof STEPS)[number], string> = {
  confirmed: "Confirmed",
  processing: "Preparing",
  packed: "Packed",
  shipped: "Shipped",
  out_for_delivery: "Out for delivery",
  delivered: "Delivered",
};
// "Ready for dispatch" is shown to customers as "Packed"; a fully returned order stays on "Delivered".
const STEP_INDEX: Record<string, number> = { ...Object.fromEntries(STEPS.map((s, i) => [s, i])), ready_for_dispatch: 2, returned: 5 };

export function OrderDetail({ orderRef }: { orderRef: string }) {
  const qc = useQueryClient();
  const placed = useSearchParams().get("placed") === "1";
  const q = useQuery({ queryKey: ["order", orderRef], queryFn: () => api<Order>(`/account/orders/${encodeURIComponent(orderRef)}`) });
  const { pay, paying } = usePayOrder();
  const cancel = useMutation({
    mutationFn: () => api<Order>(`/account/orders/${q.data!.id}/cancel`, { method: "POST", body: {} }),
    onSuccess: (o) => {
      qc.setQueryData(["order", orderRef], o);
      qc.invalidateQueries({ queryKey: ["orders"] });
      toast.success("Order cancelled");
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Could not cancel"),
  });

  const [cancelling, setCancelling] = useState(false);
  const [returning, setReturning] = useState<OrderItem | null>(null);
  const [ret, setRet] = useState({ quantity: 1, reason: "", details: "" });
  const cancelPlaced = useMutation({
    mutationFn: () => api<Order>(`/account/orders/${q.data!.id}/cancel`, { method: "POST", body: {} }),
    onSuccess: (o) => {
      qc.setQueryData(["order", orderRef], o);
      qc.invalidateQueries({ queryKey: ["orders"] });
      setCancelling(false);
      toast.success(o.payment_method === "cod" ? "Order cancelled" : "Order cancelled. Your refund is on its way (5–7 working days).");
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Could not cancel"),
  });
  const requestReturn = useMutation({
    mutationFn: () => api(`/account/orders/${q.data!.id}/returns`, {
      method: "POST",
      body: { order_item_id: returning!.id, quantity: ret.quantity, reason: ret.reason, details: ret.details.trim() || null },
    }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["order", orderRef] });
      qc.invalidateQueries({ queryKey: ["returns"] });
      setReturning(null);
      toast.success("Return requested. We'll get back to you within two working days.");
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Could not request the return"),
  });

  if (q.isLoading) return <LoadingRows rows={5} />;
  if (q.isError || !q.data) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const o = q.data;
  const addr = o.shipping_address;

  return (
    <div className="grid gap-6">
      <Link href="/account/orders" className="flex items-center gap-1 text-sm text-muted-foreground hover:text-ink"><ArrowLeft className="size-4" /> All orders</Link>

      {placed && o.status !== "pending_payment" && o.status !== "cancelled" && (
        <div className="flex items-start gap-3 border border-burgundy/30 bg-burgundy/5 p-5">
          <CheckCircle2 className="mt-0.5 size-6 shrink-0 text-burgundy" />
          <div>
            <p className="display text-2xl">JazakAllah khair, your order is confirmed</p>
            <p className="text-sm text-muted-foreground">We&apos;ve emailed a confirmation to {o.contact_email}.</p>
          </div>
        </div>
      )}

      {o.can_pay && (
        <div className="flex flex-wrap items-center justify-between gap-3 border border-gold/40 bg-gold/10 p-5 text-sm">
          <span className="flex items-start gap-2">
            <Clock className="mt-0.5 size-4 shrink-0" />
            <span>
              {o.payment_status === "failed" ? "Your last payment attempt failed. " : "Payment is pending. "}
              Items are held for you{o.payment_expires_at ? ` until ${fmtDateTime(o.payment_expires_at)}` : ""}.
            </span>
          </span>
          <div className="flex gap-2">
            <Button variant="outline" size="sm" disabled={cancel.isPending} onClick={() => cancel.mutate()}>Cancel order</Button>
            <Button size="sm" disabled={paying} onClick={() => pay(o.id).then((r) => r && qc.setQueryData(["order", orderRef], r))}>
              <CreditCard /> Pay {money(o.total_paise)}
            </Button>
          </div>
        </div>
      )}

      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="eyebrow">Order</p>
          <h1 className="display text-4xl">{o.order_number}</h1>
          <p className="text-sm text-muted-foreground">Placed {fmtDateTime(o.placed_at ?? o.created_at)}</p>
        </div>
        <div className="flex gap-2">
          <StatusBadge status={o.status} />
          <StatusBadge status={o.payment_status} />
        </div>
      </header>
      {o.status === "cancelled" && o.cancel_reason && <p className="text-sm text-muted-foreground">Cancelled: {o.cancel_reason}</p>}

      <div className="grid gap-6 lg:grid-cols-[1fr_300px]">
        <div className="grid gap-5">
          <OrderBody o={o}
            onCancel={() => setCancelling(true)}
            onReturn={(item) => { setReturning(item); setRet({ quantity: 1, reason: "", details: "" }); }} />
        </div>
        <aside className="grid h-fit gap-5">
          <section className="border bg-card p-5 text-sm">
            <h2 className="mb-3 font-medium">Payment</h2>
            <dl className="space-y-1.5">
              <Line label="Subtotal" value={money(o.subtotal_paise)} />
              {o.discount_paise > 0 && <Line label={`Discount${o.coupon_code ? ` (${o.coupon_code})` : ""}`} value={`−${money(o.discount_paise)}`} />}
              <Line label="Shipping" value={o.shipping_paise ? money(o.shipping_paise) : "Free"} />
              <Line label="Total" value={money(o.total_paise)} strong />
              {o.refunded_paise > 0 && <Line label="Refunded" value={money(o.refunded_paise)} />}
            </dl>
            <p className="mt-3 text-muted-foreground">{o.payment_method === "cod" ? "Cash on delivery" : "Paid online via Razorpay"}</p>
          </section>
          <section className="border bg-card p-5 text-sm">
            <h2 className="mb-3 font-medium">Delivering to</h2>
            <p className="text-muted-foreground">
              <span className="text-ink">{addr.full_name}</span><br />
              {[addr.line1, addr.line2, addr.landmark].filter(Boolean).join(", ")}<br />
              {addr.city}, {addr.state} {addr.postal_code}<br />{addr.phone}
            </p>
          </section>
          {o.customer_note && (
            <section className="border bg-card p-5 text-sm">
              <h2 className="mb-2 font-medium">Your note</h2>
              <p className="whitespace-pre-line text-muted-foreground">{o.customer_note}</p>
            </section>
          )}
          {o.history.length > 0 && (
            <section className="border bg-card p-5 text-sm">
              <h2 className="mb-3 font-medium">Activity</h2>
              <ol className="space-y-3 border-l pl-4">
                {o.history.map((h, i) => (
                  <li key={i}>
                    <p>{titleCase(h.to_status)}</p>
                    <p className="text-xs text-muted-foreground">{fmtDateTime(h.created_at)}{h.note && ` · ${h.note}`}</p>
                  </li>
                ))}
              </ol>
            </section>
          )}
        </aside>
      </div>

      <Dialog open={cancelling} onOpenChange={setCancelling}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Cancel order {o.order_number}?</DialogTitle>
            <DialogDescription>
              {o.payment_method === "cod" ? "Nothing has been charged." : `You'll be refunded ${money(o.total_paise - o.refunded_paise)} to your original payment method.`}
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setCancelling(false)}>Keep it</Button>
            <Button variant="destructive" disabled={cancelPlaced.isPending} onClick={() => cancelPlaced.mutate()}>Cancel order</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={!!returning} onOpenChange={(v) => !v && setReturning(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Return {returning?.product_title}</DialogTitle>
            <DialogDescription>
              Return window closes {fmtDate(o.return_deadline)}. Once we approve, send the item back; you&apos;re refunded when it arrives and has been checked.
            </DialogDescription>
          </DialogHeader>
          <form className="grid gap-3" onSubmit={(e) => { e.preventDefault(); requestReturn.mutate(); }}>
            {returning && returning.returnable_quantity > 1 && (
              <label className="grid gap-1.5 text-sm">Quantity
                <NativeSelect value={ret.quantity} onChange={(e) => setRet({ ...ret, quantity: Number(e.target.value) })}>
                  {Array.from({ length: returning.returnable_quantity }, (_, i) => <option key={i + 1} value={i + 1}>{i + 1}</option>)}
                </NativeSelect>
              </label>
            )}
            <label className="grid gap-1.5 text-sm">Reason
              <NativeSelect required value={ret.reason} onChange={(e) => setRet({ ...ret, reason: e.target.value })}>
                <option value="" disabled>Choose a reason</option>
                {Object.entries(RETURN_REASONS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </NativeSelect>
            </label>
            <label className="grid gap-1.5 text-sm">Details{["damaged", "wrong_item", "not_as_described"].includes(ret.reason) ? "" : " (optional)"}
              <Textarea value={ret.details} maxLength={2000} onChange={(e) => setRet({ ...ret, details: e.target.value })}
                required={["damaged", "wrong_item", "not_as_described"].includes(ret.reason)} placeholder="What went wrong?" />
            </label>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setReturning(null)}>Cancel</Button>
              <Button type="submit" disabled={!ret.reason || requestReturn.isPending}><RotateCcw /> Request return</Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}

function OrderBody({ o, onCancel, onReturn }: { o: Order; onCancel: () => void; onReturn: (item: OrderItem) => void }) {
  const stepIdx = STEP_INDEX[o.status] ?? -1;
  const showSteps = !["pending_payment", "cancelled"].includes(o.status);
  return (
    <section className="border bg-card" aria-label="Items and delivery">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b px-5 py-3 text-sm">
        <span className="text-muted-foreground">{o.items.length} item{o.items.length === 1 ? "" : "s"}</span>
        <AskYaqutButton orderId={o.id} label="Ask about this order" variant="ghost" />
      </div>
      {showSteps && stepIdx >= 0 && (
        <ol className="grid grid-cols-6 gap-1 px-5 pt-4 text-center text-[11px] text-muted-foreground" aria-label="Progress">
          {STEPS.map((s, i) => (
            <li key={s} className="grid gap-1.5">
              <span className={`h-1 rounded-full ${i <= stepIdx ? "bg-burgundy" : "bg-muted"}`} />
              <span className={i <= stepIdx ? "text-ink" : undefined}>{STEP_LABEL[s]}</span>
            </li>
          ))}
        </ol>
      )}
      {o.shipments.filter((sh) => sh.direction === "forward").map((sh) => (
        <div key={sh.id} className="mx-5 mt-4 flex flex-wrap items-center justify-between gap-2 rounded bg-paper px-3 py-2 text-sm">
          <span className="flex items-center gap-2"><Truck className="size-4 text-burgundy" /> {sh.carrier} · <span className="font-mono">{sh.tracking_number}</span></span>
          {sh.tracking_url && <a href={sh.tracking_url} target="_blank" rel="noopener noreferrer" className="text-burgundy hover:underline">Track with courier</a>}
        </div>
      ))}
      <ul className="divide-y">
        {o.items.map((i) => (
          <li key={i.id} className="flex gap-4 p-5">
            <Link href={`/p/${i.product_slug}`} className="relative aspect-[4/5] w-16 shrink-0 overflow-hidden bg-muted">
              {i.image_url && <Image src={i.image_url} alt="" fill sizes="64px" className="object-cover" unoptimized />}
            </Link>
            <div className="min-w-0 flex-1 text-sm">
              <Link href={`/p/${i.product_slug}`} className="font-medium hover:text-burgundy">{i.product_title}</Link>
              {i.variant_title && i.variant_title !== "Default" && <p className="text-muted-foreground">{i.variant_title}</p>}
              {i.customization.map((c) => (
                <p key={c.field_id} className="text-muted-foreground">{c.label}: <span dir={c.rtl ? "rtl" : undefined} className={c.rtl ? "text-arabic text-ink" : "text-ink"}>{c.value}</span></p>
              ))}
              <p className="text-muted-foreground">Qty {i.quantity} × {money(i.unit_price_paise)}</p>
            </div>
            <div className="flex flex-col items-end gap-1.5 text-sm">
              <span className="tabular-nums">{money(i.line_total_paise - i.discount_paise)}</span>
              {i.status !== "active" && <StatusBadge status={i.status} />}
              {i.returnable_quantity > 0 && (
                <button className="text-xs text-burgundy hover:underline" onClick={() => onReturn(i)}>Return item</button>
              )}
            </div>
          </li>
        ))}
      </ul>
      {o.returns.length > 0 && (
        <ul className="grid gap-1 border-t px-5 py-3 text-sm">
          {o.returns.map((r) => (
            <li key={r.id} className="flex items-center justify-between gap-2">
              <span className="text-muted-foreground">Return: {r.quantity} × {r.product_title}{r.staff_note ? ` · “${r.staff_note}”` : ""}</span>
              <StatusBadge status={r.status} />
            </li>
          ))}
        </ul>
      )}
      {o.can_cancel && o.status === "confirmed" && (
        <div className="flex items-center border-t px-5 py-3 text-sm">
          <button className="text-destructive hover:underline" onClick={onCancel}>Cancel this order</button>
          <span className="ml-3 text-xs text-muted-foreground">Possible until we start preparing it.</span>
        </div>
      )}
    </section>
  );
}

function Line({ label, value, strong }: { label: string; value: string; strong?: boolean }) {
  return (
    <div className={`flex justify-between ${strong ? "border-t pt-2 font-medium" : ""}`}>
      <dt>{label}</dt>
      <dd className="tabular-nums">{value}</dd>
    </div>
  );
}
