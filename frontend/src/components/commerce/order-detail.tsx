"use client";

import Image from "next/image";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ArrowLeft, CheckCircle2, Clock, CreditCard } from "lucide-react";
import { ErrorState, LoadingRows, StatusBadge } from "@/components/dashboard/ui";
import { Button } from "@/components/ui/button";
import { usePayOrder } from "@/hooks/use-orders";
import { api, ApiError } from "@/lib/api/client";
import { fmtDateTime, money, titleCase } from "@/lib/format";
import type { Order, SellerOrder } from "@/lib/types";

const STEPS = ["awaiting_acceptance", "accepted", "ready_to_ship", "shipped", "delivered"] as const;
const STEP_LABEL: Record<(typeof STEPS)[number], string> = {
  awaiting_acceptance: "Ordered",
  accepted: "Accepted",
  ready_to_ship: "Packed",
  shipped: "Shipped",
  delivered: "Delivered",
};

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

  if (q.isLoading) return <LoadingRows rows={5} />;
  if (q.isError || !q.data) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const o = q.data;
  const addr = o.shipping_address;

  return (
    <div className="grid gap-6">
      <Link href="/account/orders" className="flex items-center gap-1 text-sm text-muted-foreground hover:text-ink"><ArrowLeft className="size-4" /> All orders</Link>

      {placed && o.status !== "pending_payment" && o.status !== "cancelled" && (
        <div className="flex items-start gap-3 border border-emerald/30 bg-emerald/5 p-5">
          <CheckCircle2 className="mt-0.5 size-6 shrink-0 text-emerald" />
          <div>
            <p className="display text-2xl">JazakAllah khair, your order is placed</p>
            <p className="text-sm text-muted-foreground">
              We&apos;ve emailed a confirmation to {o.contact_email}.
              {o.seller_orders.length > 1 && ` Your pieces come from ${o.seller_orders.length} artists and will arrive in separate parcels.`}
            </p>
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
          {o.seller_orders.map((so) => <Parcel key={so.id} so={so} />)}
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
                {o.history.filter((h) => !h.seller_order_id).map((h, i) => (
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
    </div>
  );
}

function Parcel({ so }: { so: SellerOrder }) {
  const idx = STEPS.indexOf(so.status as (typeof STEPS)[number]);
  const stepIdx = so.status === "processing" ? 1 : idx;
  const showSteps = !["pending_payment", "cancelled", "rejected"].includes(so.status);
  return (
    <section className="border bg-card" aria-label={`Parcel ${so.sub_order_number}`}>
      <div className="flex flex-wrap items-center justify-between gap-2 border-b px-5 py-3 text-sm">
        <span>
          <span className="text-muted-foreground">{so.sub_order_number} · from </span>
          <Link href={`/artists/${so.store_slug}`} className="font-medium hover:underline">{so.store_name}</Link>
        </span>
        <StatusBadge status={so.status} />
      </div>
      {showSteps && stepIdx >= 0 && (
        <ol className="grid grid-cols-5 gap-1 px-5 pt-4 text-center text-[11px] text-muted-foreground" aria-label="Progress">
          {STEPS.map((s, i) => (
            <li key={s} className="grid gap-1.5">
              <span className={`h-1 rounded-full ${i <= stepIdx ? "bg-emerald" : "bg-muted"}`} />
              <span className={i <= stepIdx ? "text-ink" : undefined}>{STEP_LABEL[s]}</span>
            </li>
          ))}
        </ol>
      )}
      {so.cancel_reason && so.status === "cancelled" && <p className="px-5 pt-3 text-sm text-muted-foreground">{so.cancel_reason}</p>}
      <ul className="divide-y">
        {so.items.map((i) => (
          <li key={i.id} className="flex gap-4 p-5">
            <Link href={`/p/${i.product_slug}`} className="relative aspect-[4/5] w-16 shrink-0 overflow-hidden bg-muted">
              {i.image_url && <Image src={i.image_url} alt="" fill sizes="64px" className="object-cover" unoptimized />}
            </Link>
            <div className="min-w-0 flex-1 text-sm">
              <Link href={`/p/${i.product_slug}`} className="font-medium hover:text-emerald">{i.product_title}</Link>
              {i.variant_title && i.variant_title !== "Default" && <p className="text-muted-foreground">{i.variant_title}</p>}
              {i.customization.map((c) => (
                <p key={c.field_id} className="text-muted-foreground">{c.label}: <span dir={c.rtl ? "rtl" : undefined} className={c.rtl ? "text-arabic text-ink" : "text-ink"}>{c.value}</span></p>
              ))}
              <p className="text-muted-foreground">Qty {i.quantity} × {money(i.unit_price_paise)}</p>
            </div>
            <span className="text-sm tabular-nums">{money(i.line_total_paise - i.discount_paise)}</span>
          </li>
        ))}
      </ul>
      <div className="flex justify-end gap-6 border-t px-5 py-3 text-sm text-muted-foreground">
        <span>Shipping {so.shipping_paise ? money(so.shipping_paise) : "free"}</span>
        <span className="text-ink">Parcel total {money(so.total_paise)}</span>
      </div>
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
