"use client";

import Image from "next/image";
import Link from "next/link";
import { useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Ban, PackageCheck, Undo2 } from "lucide-react";
import { ActionDialog } from "@/components/dashboard/action-dialog";
import { DataTable } from "@/components/dashboard/data-table";
import { ErrorState, LoadingRows, NativeSelect, PageHeader, Panel, StatusBadge } from "@/components/dashboard/ui";
import { Field } from "@/components/form";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { hasPermission, useMe } from "@/hooks/use-auth";
import { api, newIdempotencyKey } from "@/lib/api/client";
import type { AdminOrder, AdminSellerOrder } from "@/lib/admin-types";
import { fmtDateTime, money, rupeesToPaise, titleCase } from "@/lib/format";
import { RETURN_REASONS } from "@/lib/types";

function Row({ label, value, strong }: { label: string; value: React.ReactNode; strong?: boolean }) {
  return (
    <div className={`flex justify-between gap-4 ${strong ? "font-medium" : "text-muted-foreground"}`}>
      <span>{label}</span>
      <span className="tabular-nums text-ink">{value}</span>
    </div>
  );
}

export function AdminOrderView({ orderId }: { orderId: string }) {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const key = ["admin", "order", orderId];
  const q = useQuery({ queryKey: key, queryFn: () => api<AdminOrder>(`/admin/orders/${orderId}`) });
  const done = (msg: string) => (o: AdminOrder) => {
    qc.setQueryData(key, o);
    qc.invalidateQueries({ queryKey: ["admin", "orders"] });
    toast.success(msg);
  };

  const [cancelling, setCancelling] = useState<AdminSellerOrder | null>(null);
  const cancel = useMutation({
    mutationFn: ({ so, reason }: { so: AdminSellerOrder; reason: string }) =>
      api<AdminOrder>(`/admin/orders/${orderId}/parcels/${so.id}/cancel`, { method: "POST", body: { reason } }),
    onSuccess: (o) => { done("Parcel cancelled")(o); setCancelling(null); },
  });
  const deliver = useMutation({
    mutationFn: (so: AdminSellerOrder) => api<AdminOrder>(`/admin/orders/${orderId}/parcels/${so.id}/deliver`, { method: "POST", body: {} }),
    onSuccess: done("Marked delivered"),
    onError: (e) => toast.error(e.message),
  });

  const [refunding, setRefunding] = useState(false);
  const refundKey = useRef<string | null>(null);
  const refund = useMutation({
    mutationFn: (body: Record<string, unknown>) => {
      refundKey.current ??= newIdempotencyKey();
      return api<AdminOrder>(`/admin/orders/${orderId}/refunds`, { method: "POST", body: { ...body, idempotency_key: refundKey.current } });
    },
    onSuccess: (o) => { done("Refund issued")(o); setRefunding(false); refundKey.current = null; },
  });

  if (q.isLoading) return <LoadingRows rows={6} />;
  if (q.error || !q.data) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const o = q.data;
  const a = o.shipping_address;
  const canManage = hasPermission(me, "orders:manage");
  const canRefund = hasPermission(me, "refunds:issue") && !["pending", "failed", "expired"].includes(o.payment_status);
  const refundable = o.total_paise - o.refunded_paise;

  return (
    <>
      <PageHeader
        back={{ href: "/admin/orders", label: "Orders" }}
        title={o.order_number}
        description={<>Placed {fmtDateTime(o.placed_at ?? o.created_at)} · {o.payment_method === "cod" ? "Cash on delivery" : "Paid online"}</>}
        actions={
          <>
            <StatusBadge status={o.status} />
            <StatusBadge status={o.payment_status} />
            {canRefund && refundable > 0 && (
              <Button variant="outline" size="sm" onClick={() => { refund.reset(); setRefunding(true); }}>
                <Undo2 /> Issue refund
              </Button>
            )}
          </>
        }
      />
      <div className="grid gap-6 lg:grid-cols-[2fr_1fr]">
        <div className="grid content-start gap-6">
          {o.seller_orders.map((so) => (
            <Panel
              key={so.id}
              title={`${so.store_name} · ${so.sub_order_number}`}
              actions={
                <div className="flex flex-wrap items-center gap-2">
                  <StatusBadge status={so.status} />
                  {canManage && so.can_deliver && (
                    <Button size="sm" variant="outline" disabled={deliver.isPending} onClick={() => deliver.mutate(so)}>
                      <PackageCheck /> Mark delivered
                    </Button>
                  )}
                  {canManage && so.can_cancel && (
                    <Button size="sm" variant="destructive" onClick={() => { cancel.reset(); setCancelling(so); }}>
                      <Ban /> Cancel parcel
                    </Button>
                  )}
                </div>
              }
            >
              <ul className="divide-y">
                {so.items.map((i) => (
                  <li key={i.id} className="flex gap-3 py-3 first:pt-0">
                    <div className="relative size-14 shrink-0 overflow-hidden rounded bg-muted">
                      {i.image_url && <Image src={i.image_url} alt="" fill sizes="56px" className="object-cover" unoptimized />}
                    </div>
                    <div className="min-w-0 flex-1 text-sm">
                      <Link href={`/p/${i.product_slug}`} className="font-medium hover:text-emerald">{i.product_title}</Link>
                      <p className="text-xs text-muted-foreground">
                        {[i.variant_title, `SKU ${i.sku}`, `${i.quantity} × ${money(i.unit_price_paise)}`].filter(Boolean).join(" · ")}
                      </p>
                      {i.customization.map((c) => (
                        <p key={c.field_id} className="text-xs"><span className="text-muted-foreground">{c.label}:</span> <span dir={c.rtl ? "rtl" : undefined}>{c.value}</span></p>
                      ))}
                    </div>
                    <div className="text-right text-sm tabular-nums">
                      {money(i.line_total_paise)}
                      {i.status !== "active" && <div className="mt-1"><StatusBadge status={i.status} /></div>}
                    </div>
                  </li>
                ))}
              </ul>
              <div className="mt-3 grid gap-4 border-t pt-3 text-sm md:grid-cols-2">
                <div className="grid gap-1">
                  <Row label="Items" value={money(so.subtotal_paise)} />
                  {so.discount_paise > 0 && <Row label="Discount" value={`−${money(so.discount_paise)}`} />}
                  <Row label="Shipping" value={money(so.shipping_paise)} />
                  <Row label="Parcel total" value={money(so.total_paise)} strong />
                  {so.refunded_paise > 0 && <Row label="Refunded" value={`−${money(so.refunded_paise)}`} />}
                </div>
                <div className="grid gap-1">
                  <Row label="Commission" value={money(so.commission_paise)} />
                  <Row label="TCS" value={money(so.tcs_paise)} />
                  <Row label="TDS" value={money(so.tds_paise)} />
                  <Row label="Seller payable" value={money(so.seller_net_paise)} strong />
                </div>
              </div>
              {so.cancel_reason && <p className="mt-3 text-sm text-destructive">Cancelled: {so.cancel_reason}</p>}
              {so.shipments.map((s) => (
                <p key={s.id} className="mt-3 text-sm">
                  <span className="text-muted-foreground">{s.direction === "return" ? "Return shipment" : "Shipped"} via {s.carrier}:</span>{" "}
                  {s.tracking_url ? <a href={s.tracking_url} target="_blank" rel="noreferrer" className="text-emerald underline">{s.tracking_number}</a> : s.tracking_number}{" "}
                  <StatusBadge status={s.status} />
                </p>
              ))}
              {so.returns.map((r) => (
                <div key={r.id} className="mt-3 rounded-md border bg-paper p-3 text-sm">
                  <div className="flex items-center justify-between gap-2">
                    <span>Return: {r.quantity} × {r.product_title} ({RETURN_REASONS[r.reason] ?? r.reason})</span>
                    <StatusBadge status={r.status} />
                  </div>
                  {r.details && <p className="mt-1 text-muted-foreground">{r.details}</p>}
                  {r.seller_note && <p className="mt-1 text-muted-foreground">Seller: {r.seller_note}</p>}
                </div>
              ))}
            </Panel>
          ))}

          <Panel title="Payments">
            {o.payments.length === 0 ? <p className="text-sm text-muted-foreground">{o.payment_method === "cod" ? "Cash on delivery: collected by the courier." : "No payment attempts yet."}</p> : (
              <DataTable
                rows={o.payments}
                rowKey={(p) => p.id}
                columns={[
                  { header: "Created", cell: (p) => fmtDateTime(p.created_at) },
                  { header: "Razorpay", cell: (p) => <span className="font-mono text-xs">{p.provider_payment_id ?? p.provider_order_id ?? "-"}</span> },
                  { header: "Method", cell: (p) => p.method ?? "-" },
                  { header: "Status", cell: (p) => <><StatusBadge status={p.status} />{p.failure_reason && <div className="mt-1 text-xs text-destructive">{p.failure_reason}</div>}</> },
                  { header: "Amount", align: "right", cell: (p) => money(p.amount_paise) },
                ]}
              />
            )}
          </Panel>

          {o.refunds.length > 0 && (
            <Panel title="Refunds">
              <DataTable
                rows={o.refunds}
                rowKey={(r) => r.id}
                columns={[
                  { header: "Created", cell: (r) => fmtDateTime(r.created_at) },
                  { header: "Reason", cell: (r) => <>{r.reason}{r.failure_reason && <div className="text-xs text-muted-foreground">{r.failure_reason}</div>}</> },
                  { header: "Status", cell: (r) => <StatusBadge status={r.status} /> },
                  { header: "Reference", cell: (r) => <span className="font-mono text-xs">{r.provider_refund_id ?? (r.manual ? "Manual" : "-")}</span> },
                  { header: "Amount", align: "right", cell: (r) => money(r.amount_paise) },
                ]}
              />
            </Panel>
          )}
        </div>

        <div className="grid content-start gap-6">
          <Panel title="Customer">
            <div className="grid gap-1 text-sm">
              <Link href={`/admin/customers/${o.customer.id}`} className="font-medium hover:text-emerald">{o.customer.full_name ?? o.customer.email}</Link>
              <span className="text-muted-foreground">{o.customer.email}</span>
              {o.customer.phone && <span className="text-muted-foreground">{o.customer.phone}</span>}
            </div>
          </Panel>
          <Panel title="Ship to">
            <p className="text-sm leading-relaxed text-muted-foreground">
              <span className="text-ink">{a.full_name}</span><br />
              {[a.line1, a.line2, a.landmark].filter(Boolean).join(", ")}<br />
              {a.city}, {a.state} {a.postal_code}<br />{a.phone}
            </p>
            {o.customer_note && <p className="mt-3 border-t pt-3 text-sm">Note: {o.customer_note}</p>}
          </Panel>
          <Panel title="Totals">
            <div className="grid gap-1 text-sm">
              <Row label="Items" value={money(o.subtotal_paise)} />
              {o.discount_paise > 0 && <Row label={`Discount${o.coupon_code ? ` (${o.coupon_code})` : ""}`} value={`−${money(o.discount_paise)}`} />}
              <Row label="Shipping" value={money(o.shipping_paise)} />
              <Row label="GST included" value={money(o.tax_paise)} />
              <Row label="Total" value={money(o.total_paise)} strong />
              {o.refunded_paise > 0 && <Row label="Refunded" value={`−${money(o.refunded_paise)}`} />}
            </div>
          </Panel>
          <Panel title="History">
            <ol className="grid gap-3 text-sm">
              {o.history.map((h, i) => {
                const so = o.seller_orders.find((s) => s.id === h.seller_order_id);
                return (
                  <li key={i} className="border-l-2 border-gold/40 pl-3">
                    <p>{titleCase(h.to_status)}{so && <span className="text-muted-foreground"> · {so.store_name}</span>}</p>
                    <p className="text-xs text-muted-foreground">{fmtDateTime(h.created_at)}{h.actor_role && ` · by ${h.actor_role}`}</p>
                    {h.note && <p className="text-xs text-muted-foreground">{h.note}</p>}
                  </li>
                );
              })}
            </ol>
          </Panel>
        </div>
      </div>

      <ActionDialog
        open={!!cancelling}
        onOpenChange={(v) => !v && setCancelling(null)}
        title={`Cancel ${cancelling?.sub_order_number ?? "parcel"}?`}
        description="Stock is returned, the customer is refunded for this parcel and the seller's earnings are reversed."
        submitLabel="Cancel parcel"
        destructive
        pending={cancel.isPending}
        error={cancel.error}
        onSubmit={(v) => cancelling && cancel.mutate({ so: cancelling, reason: v.reason })}
      >
        <Field label="Reason (shared with the customer and seller)" name="reason">
          <Textarea id="reason" name="reason" required minLength={3} maxLength={255} className="bg-white" />
        </Field>
      </ActionDialog>

      <ActionDialog
        open={refunding}
        onOpenChange={setRefunding}
        title="Issue a refund"
        description={<>Up to {money(refundable)} can be refunded. {o.payment_method === "cod" ? "For COD orders the refund is recorded for manual bank transfer." : "Online refunds go back to the original payment method."}</>}
        submitLabel="Issue refund"
        pending={refund.isPending}
        error={refund.error}
        onSubmit={(v) =>
          refund.mutate({
            amount_paise: rupeesToPaise(v.amount),
            reason: v.reason,
            seller_order_id: v.seller_order_id || null,
            charge_seller: v.charge_seller === "on",
          })
        }
      >
        <Field label="Amount (₹)" name="amount">
          <Input id="amount" name="amount" type="number" min="1" step="0.01" max={refundable / 100} required className="h-10 bg-white" />
        </Field>
        <Field label="Reason" name="reason">
          <Input id="reason" name="reason" required minLength={3} maxLength={255} className="h-10 bg-white" placeholder="e.g. Goodwill for delayed delivery" />
        </Field>
        <Field label="Parcel (optional)" name="seller_order_id">
          <NativeSelect id="seller_order_id" name="seller_order_id" defaultValue="">
            <option value="">Whole order</option>
            {o.seller_orders.map((so) => <option key={so.id} value={so.id}>{so.sub_order_number} · {so.store_name}</option>)}
          </NativeSelect>
        </Field>
        <label className="flex items-start gap-2 text-sm">
          <input type="checkbox" name="charge_seller" className="mt-1" />
          <span>Charge the seller (deduct from their earnings). Leave unticked for a platform-funded goodwill refund.</span>
        </label>
      </ActionDialog>
    </>
  );
}
