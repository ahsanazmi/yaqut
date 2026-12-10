"use client";

import Image from "next/image";
import Link from "next/link";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ArrowLeft, Check, PackageCheck, Printer, Truck, X } from "lucide-react";
import { ErrorState, LoadingRows, StatusBadge } from "@/components/dashboard/ui";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { api, ApiError } from "@/lib/api/client";
import { fmtDateTime, money, titleCase } from "@/lib/format";
import { RETURN_REASONS, type SellerOrderDetail } from "@/lib/types";

type Dialogs = "reject" | "cancel" | "ship" | null;

export function SellerOrderView({ id }: { id: string }) {
  const qc = useQueryClient();
  const key = ["seller", "order", id];
  const q = useQuery({ queryKey: key, queryFn: () => api<SellerOrderDetail>(`/seller/orders/${id}`) });
  const [dialog, setDialog] = useState<Dialogs>(null);
  const [reason, setReason] = useState("");
  const [ship, setShip] = useState({ carrier: "", tracking_number: "", tracking_url: "", weight_grams: "" });
  const carriers = useQuery({ queryKey: ["carriers"], queryFn: () => api<string[]>("/seller/orders/carriers"), staleTime: Infinity, enabled: dialog === "ship" });

  const act = useMutation({
    mutationFn: ({ action, body }: { action: string; body?: unknown }) =>
      api<SellerOrderDetail>(`/seller/orders/${id}/${action}`, { method: "POST", body: body ?? {} }),
    onSuccess: (data, v) => {
      qc.setQueryData(key, data);
      qc.invalidateQueries({ queryKey: ["seller", "orders"] });
      qc.invalidateQueries({ queryKey: ["seller", "dashboard"] });
      setDialog(null);
      setReason("");
      toast.success({ accept: "Order accepted", reject: "Order declined and customer refunded", cancel: "Order cancelled", ready: "Marked as packed", ship: "Marked as shipped", deliver: "Marked as delivered" }[v.action] ?? "Updated");
    },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Could not update the order"),
  });

  if (q.isLoading) return <LoadingRows rows={6} />;
  if (q.isError || !q.data) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const o = q.data;
  const a = new Set(o.allowed_actions);
  const addr = o.shipping_address;
  const busy = act.isPending;

  return (
    <div className="grid gap-6">
      <div className="flex items-center justify-between print:hidden">
        <Link href="/seller/orders" className="flex items-center gap-1 text-sm text-muted-foreground hover:text-ink"><ArrowLeft className="size-4" /> Orders</Link>
        <Button variant="outline" size="sm" onClick={() => window.print()}><Printer /> Packing slip</Button>
      </div>

      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="eyebrow">Order {o.order_number}</p>
          <h1 className="display text-4xl">{o.sub_order_number}</h1>
          <p className="text-sm text-muted-foreground">Placed {fmtDateTime(o.placed_at)} · {o.payment_method === "cod" ? "Cash on delivery: collect " + money(o.total_paise) : "Prepaid"}</p>
        </div>
        <StatusBadge status={o.status} />
      </header>

      {(a.size > 0) && (
        <div className="flex flex-wrap gap-2 rounded-lg border bg-ivory p-4 print:hidden">
          {a.has("accept") && <Button disabled={busy} onClick={() => act.mutate({ action: "accept" })}><Check /> Accept order</Button>}
          {a.has("ready") && <Button variant="outline" disabled={busy} onClick={() => act.mutate({ action: "ready" })}><PackageCheck /> Mark packed</Button>}
          {a.has("ship") && <Button disabled={busy} onClick={() => setDialog("ship")}><Truck /> Add tracking & ship</Button>}
          {a.has("deliver") && <Button disabled={busy} onClick={() => act.mutate({ action: "deliver" })}><Check /> Confirm delivered</Button>}
          {a.has("reject") && <Button variant="outline" disabled={busy} onClick={() => setDialog("reject")}><X /> Decline</Button>}
          {a.has("cancel") && <Button variant="ghost" className="text-destructive" disabled={busy} onClick={() => setDialog("cancel")}>Cancel order</Button>}
          {o.status === "awaiting_acceptance" && <p className="w-full text-xs text-muted-foreground">Orders not accepted within 72 hours are cancelled automatically and the customer is refunded.</p>}
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-[1fr_320px]">
        <div className="grid h-fit gap-6">
          <section className="rounded-lg border bg-card">
            <h2 className="border-b px-5 py-3 text-sm font-medium">Items</h2>
            <ul className="divide-y">
              {o.items.map((i) => (
                <li key={i.id} className="flex gap-4 p-5">
                  <div className="relative size-16 shrink-0 overflow-hidden rounded bg-muted">
                    {i.image_url && <Image src={i.image_url} alt="" fill sizes="64px" className="object-cover" unoptimized />}
                  </div>
                  <div className="min-w-0 flex-1 text-sm">
                    <p className="font-medium">{i.product_title}</p>
                    <p className="text-muted-foreground">SKU {i.sku}{i.variant_title && i.variant_title !== "Default" ? ` · ${i.variant_title}` : ""}</p>
                    {i.customization.length > 0 && (
                      <div className="mt-2 rounded border border-gold/40 bg-gold/5 p-2">
                        <p className="eyebrow mb-1">Personalisation</p>
                        {i.customization.map((c) => (
                          <p key={c.field_id}>{c.label}: <span dir={c.rtl ? "rtl" : undefined} className={c.rtl ? "text-arabic text-base" : "font-medium"}>{c.value}</span></p>
                        ))}
                      </div>
                    )}
                    {i.status !== "active" && <StatusBadge status={i.status} className="mt-2" />}
                  </div>
                  <div className="text-right text-sm tabular-nums">
                    <p>{i.quantity} × {money(i.unit_price_paise)}</p>
                    <p className="font-medium">{money(i.line_total_paise)}</p>
                  </div>
                </li>
              ))}
            </ul>
          </section>

          {o.shipments.length > 0 && (
            <section className="rounded-lg border bg-card p-5 text-sm">
              <h2 className="mb-3 font-medium">Shipment</h2>
              {o.shipments.map((s) => (
                <div key={s.id} className="flex flex-wrap items-center justify-between gap-2">
                  <span>{s.carrier} · <span className="font-mono">{s.tracking_number}</span></span>
                  <span className="flex items-center gap-3">
                    <StatusBadge status={s.status} />
                    {s.tracking_url && <a href={s.tracking_url} target="_blank" rel="noopener noreferrer" className="text-emerald hover:underline print:hidden">Track</a>}
                  </span>
                </div>
              ))}
            </section>
          )}

          {o.returns.length > 0 && (
            <section className="rounded-lg border bg-card p-5 text-sm print:hidden">
              <div className="mb-3 flex items-center justify-between">
                <h2 className="font-medium">Returns</h2>
                <Link href="/seller/returns" className="text-emerald hover:underline">Manage returns →</Link>
              </div>
              <ul className="grid gap-2">
                {o.returns.map((r) => (
                  <li key={r.id} className="flex items-center justify-between gap-3">
                    <span>{r.quantity} × {r.product_title} · {RETURN_REASONS[r.reason]}</span>
                    <StatusBadge status={r.status} />
                  </li>
                ))}
              </ul>
            </section>
          )}

          <section className="rounded-lg border bg-card p-5 text-sm print:hidden">
            <h2 className="mb-3 font-medium">Activity</h2>
            <ol className="space-y-2 border-l pl-4">
              {o.history.map((h, i) => (
                <li key={i}>{titleCase(h.to_status)} <span className="text-xs text-muted-foreground">· {fmtDateTime(h.created_at)}{h.note ? ` · ${h.note}` : ""}</span></li>
              ))}
            </ol>
          </section>
        </div>

        <aside className="grid h-fit gap-6">
          <section className="rounded-lg border bg-card p-5 text-sm">
            <h2 className="mb-2 font-medium">Ship to</h2>
            <p className="leading-relaxed">
              <span className="font-medium">{addr.full_name}</span><br />
              {[addr.line1, addr.line2, addr.landmark].filter(Boolean).join(", ")}{addr.line1 && <br />}
              {addr.city}, {addr.state} {addr.postal_code}<br />
              {addr.phone && <>Phone {addr.phone}</>}
            </p>
            {o.customer_note && <p className="mt-3 rounded bg-paper p-2 text-muted-foreground">“{o.customer_note}”</p>}
          </section>
          <section className="rounded-lg border bg-card p-5 text-sm print:hidden">
            <h2 className="mb-3 font-medium">Your earnings</h2>
            <dl className="space-y-1.5">
              <Row label="Items" value={money(o.subtotal_paise)} />
              {o.seller_discount_paise > 0 && <Row label="Your coupon" value={`−${money(o.seller_discount_paise)}`} />}
              <Row label="Shipping charged" value={money(o.shipping_paise)} />
              <Row label={`Commission (${(o.commission_rate_bps / 100).toFixed(1)}%)`} value={`−${money(o.commission_paise)}`} />
              <Row label="TCS" value={`−${money(o.tcs_paise)}`} />
              <Row label="TDS" value={`−${money(o.tds_paise)}`} />
              <Row label="Net payable" value={money(o.seller_net_paise)} strong />
              {o.refunded_paise > 0 && <Row label="Refunded to customer" value={money(o.refunded_paise)} />}
            </dl>
            {o.discount_paise > o.seller_discount_paise && <p className="mt-2 text-xs text-muted-foreground">Marketplace coupons are funded by us and don&apos;t reduce your earnings.</p>}
          </section>
        </aside>
      </div>

      <Dialog open={dialog === "reject" || dialog === "cancel"} onOpenChange={(v) => !v && setDialog(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{dialog === "reject" ? "Decline this order?" : "Cancel this order?"}</DialogTitle>
            <DialogDescription>The customer is told the reason and {o.payment_method === "cod" ? "nothing is charged" : "refunded in full for this parcel"}. Stock is returned to your inventory.</DialogDescription>
          </DialogHeader>
          <Label htmlFor="reason">Reason</Label>
          <Textarea id="reason" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={255} placeholder="e.g. The frame size is no longer available" />
          <DialogFooter>
            <Button variant="outline" onClick={() => setDialog(null)}>Keep order</Button>
            <Button variant="destructive" disabled={reason.trim().length < 3 || busy} onClick={() => act.mutate({ action: dialog!, body: { reason: reason.trim() } })}>
              {dialog === "reject" ? "Decline order" : "Cancel order"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={dialog === "ship"} onOpenChange={(v) => !v && setDialog(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Ship {o.sub_order_number}</DialogTitle>
            <DialogDescription>Book the courier yourself, then enter the tracking details. The customer gets the tracking link by email.</DialogDescription>
          </DialogHeader>
          <form className="grid gap-3" onSubmit={(e) => {
            e.preventDefault();
            act.mutate({ action: "ship", body: {
              carrier: ship.carrier.trim(), tracking_number: ship.tracking_number.trim(),
              tracking_url: ship.tracking_url.trim() || null, weight_grams: ship.weight_grams ? Number(ship.weight_grams) : null,
            } });
          }}>
            <div className="grid gap-1.5">
              <Label htmlFor="carrier">Courier</Label>
              <Input id="carrier" list="carrier-list" required minLength={2} value={ship.carrier} onChange={(e) => setShip({ ...ship, carrier: e.target.value })} />
              <datalist id="carrier-list">{carriers.data?.map((c) => <option key={c} value={c} />)}</datalist>
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="awb">Tracking / AWB number</Label>
              <Input id="awb" required pattern="[A-Za-z0-9\-]{3,80}" value={ship.tracking_number} onChange={(e) => setShip({ ...ship, tracking_number: e.target.value })} />
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="turl">Tracking link (optional)</Label>
              <Input id="turl" type="url" pattern="https://.*" placeholder="https://" value={ship.tracking_url} onChange={(e) => setShip({ ...ship, tracking_url: e.target.value })} />
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="wt">Parcel weight in grams (optional)</Label>
              <Input id="wt" type="number" min={1} max={100000} value={ship.weight_grams} onChange={(e) => setShip({ ...ship, weight_grams: e.target.value })} />
            </div>
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setDialog(null)}>Cancel</Button>
              <Button type="submit" disabled={busy}><Truck /> Mark shipped</Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}

function Row({ label, value, strong }: { label: string; value: string; strong?: boolean }) {
  return (
    <div className={`flex justify-between ${strong ? "border-t pt-2 font-medium" : ""}`}>
      <dt className={strong ? undefined : "text-muted-foreground"}>{label}</dt>
      <dd className="tabular-nums">{value}</dd>
    </div>
  );
}
