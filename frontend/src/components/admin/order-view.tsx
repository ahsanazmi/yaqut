"use client";

import Image from "next/image";
import Link from "next/link";
import { useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Ban, Box, PackageCheck, PlayCircle, Truck, Undo2 } from "lucide-react";
import { ActionDialog } from "@/components/dashboard/action-dialog";
import { DataTable } from "@/components/dashboard/data-table";
import { ErrorState, LoadingRows, PageHeader, Panel, StatusBadge } from "@/components/dashboard/ui";
import { Field } from "@/components/form";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { hasPermission, useMe } from "@/hooks/use-auth";
import { api, newIdempotencyKey } from "@/lib/api/client";
import type { AdminOrder, OrderAction } from "@/lib/admin-types";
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

const ADVANCE: Partial<Record<OrderAction, { to: string; label: string; icon: React.ComponentType }>> = {
  start: { to: "processing", label: "Start processing", icon: PlayCircle },
  pack: { to: "packed", label: "Mark packed", icon: Box },
  ready: { to: "ready_for_dispatch", label: "Ready for dispatch", icon: PackageCheck },
};

export function AdminOrderView({ orderId }: { orderId: string }) {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const key = ["admin", "order", orderId];
  const q = useQuery({ queryKey: key, queryFn: () => api<AdminOrder>(`/admin/orders/${orderId}`) });
  const carriers = useQuery({
    queryKey: ["admin", "carriers"],
    queryFn: () => api<string[]>("/admin/orders/carriers"),
    staleTime: Infinity,
  });
  const done = (msg: string) => (o: AdminOrder) => {
    qc.setQueryData(key, o);
    qc.invalidateQueries({ queryKey: ["admin", "orders"] });
    qc.invalidateQueries({ queryKey: ["admin", "order-counts"] });
    toast.success(msg);
  };
  const post = (path: string, body: unknown = {}) =>
    api<AdminOrder>(`/admin/orders/${orderId}/${path}`, { method: "POST", body });

  const advance = useMutation({
    mutationFn: (to: string) => post("advance", { status: to }),
    onSuccess: done("Order updated"),
    onError: (e) => toast.error(e.message),
  });
  const outForDelivery = useMutation({
    mutationFn: () => post("out-for-delivery"),
    onSuccess: done("Marked out for delivery"),
    onError: (e) => toast.error(e.message),
  });

  const [shipping, setShipping] = useState(false);
  const ship = useMutation({
    mutationFn: (v: Record<string, string>) =>
      post("ship", {
        carrier: v.carrier.trim(),
        tracking_number: v.tracking_number.trim(),
        tracking_url: v.tracking_url.trim() || null,
        weight_grams: v.weight_grams ? Number(v.weight_grams) : null,
      }),
    onSuccess: (o) => { done("Dispatch recorded: the customer has been notified")(o); setShipping(false); },
  });

  const [delivering, setDelivering] = useState(false);
  const deliver = useMutation({
    mutationFn: () => post("deliver"),
    onSuccess: (o) => { done("Marked delivered")(o); setDelivering(false); },
  });

  const [cancelling, setCancelling] = useState(false);
  const cancel = useMutation({
    mutationFn: (reason: string) => post("cancel", { reason }),
    onSuccess: (o) => { done("Order cancelled")(o); setCancelling(false); },
  });

  const [noteDraft, setNoteDraft] = useState<string | null>(null);
  const note = useMutation({
    mutationFn: (text: string) => api<AdminOrder>(`/admin/orders/${orderId}/note`, { method: "PUT", body: { note: text } }),
    onSuccess: (o) => { done("Note saved")(o); setNoteDraft(null); },
    onError: (e) => toast.error(e.message),
  });

  const [refunding, setRefunding] = useState(false);
  const refundKey = useRef<string | null>(null);
  const refund = useMutation({
    mutationFn: (body: Record<string, unknown>) => {
      refundKey.current ??= newIdempotencyKey();
      return post("refunds", { ...body, idempotency_key: refundKey.current });
    },
    onSuccess: (o) => { done("Refund issued")(o); setRefunding(false); refundKey.current = null; },
  });

  if (q.isLoading) return <LoadingRows rows={6} />;
  if (q.error || !q.data) return <ErrorState error={q.error} retry={() => q.refetch()} />;
  const o = q.data;
  const a = o.shipping_address;
  const canManage = hasPermission(me, "orders:manage");
  const canRefund =
    hasPermission(me, "refunds:issue") && !["pending", "failed", "expired", "cod_pending"].includes(o.payment_status);
  const refundable = o.total_paise - o.refunded_paise;
  const actions = new Set(o.allowed_actions);
  const busy = advance.isPending || outForDelivery.isPending;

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

      {canManage && actions.size > 0 && (
        <div className="mb-6 flex flex-wrap items-center gap-2 rounded-lg border bg-paper p-3">
          <span className="mr-2 text-sm text-muted-foreground">Next step:</span>
          {(["start", "pack", "ready"] as const).filter((k) => actions.has(k)).map((k) => {
            const step = ADVANCE[k]!;
            const Icon = step.icon;
            return (
              <Button key={k} size="sm" variant="outline" disabled={busy} onClick={() => advance.mutate(step.to)}>
                <Icon /> {step.label}
              </Button>
            );
          })}
          {actions.has("ship") && (
            <Button size="sm" onClick={() => { ship.reset(); setShipping(true); }}>
              <Truck /> Record dispatch
            </Button>
          )}
          {actions.has("out_for_delivery") && (
            <Button size="sm" variant="outline" disabled={busy} onClick={() => outForDelivery.mutate()}>
              <Truck /> Out for delivery
            </Button>
          )}
          {actions.has("deliver") && (
            <Button size="sm" onClick={() => { deliver.reset(); setDelivering(true); }}>
              <PackageCheck /> Mark delivered
            </Button>
          )}
          {actions.has("cancel") && (
            <Button size="sm" variant="destructive" className="ml-auto" onClick={() => { cancel.reset(); setCancelling(true); }}>
              <Ban /> Cancel order
            </Button>
          )}
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-[2fr_1fr]">
        <div className="grid content-start gap-6">
          <Panel title="Items">
            <ul className="divide-y">
              {o.items.map((i) => (
                <li key={i.id} className="flex gap-3 py-3 first:pt-0">
                  <div className="relative size-14 shrink-0 overflow-hidden rounded bg-muted">
                    {i.image_url && <Image src={i.image_url} alt="" fill sizes="56px" className="object-cover" unoptimized />}
                  </div>
                  <div className="min-w-0 flex-1 text-sm">
                    <Link href={`/p/${i.product_slug}`} className="font-medium hover:text-burgundy">{i.product_title}</Link>
                    <p className="text-xs text-muted-foreground">
                      {[i.variant_title, `SKU ${i.sku}`, `${i.quantity} × ${money(i.unit_price_paise)}`].filter(Boolean).join(" · ")}
                    </p>
                    {i.customization.map((c) => (
                      <p key={c.field_id} className="text-xs">
                        <span className="text-muted-foreground">{c.label}:</span> <span dir={c.rtl ? "rtl" : undefined}>{c.value}</span>
                      </p>
                    ))}
                  </div>
                  <div className="text-right text-sm tabular-nums">
                    {money(i.line_total_paise)}
                    {i.status !== "active" && <div className="mt-1"><StatusBadge status={i.status} /></div>}
                  </div>
                </li>
              ))}
            </ul>
            {o.cancel_reason && <p className="mt-3 text-sm text-destructive">Cancelled: {o.cancel_reason}</p>}
          </Panel>

          {o.shipments.length > 0 && (
            <Panel title="Shipments">
              <ul className="grid gap-4">
                {o.shipments.map((s) => (
                  <li key={s.id} className="text-sm">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-muted-foreground">{s.direction === "return" ? "Return" : "Outbound"} via {s.carrier}:</span>
                      {s.tracking_url ? (
                        <a href={s.tracking_url} target="_blank" rel="noreferrer" className="font-mono text-burgundy underline">{s.tracking_number}</a>
                      ) : (
                        <span className="font-mono">{s.tracking_number}</span>
                      )}
                      <StatusBadge status={s.status} />
                    </div>
                    {s.events.length > 0 && (
                      <ol className="mt-2 grid gap-1 border-l-2 border-gold/40 pl-3 text-xs text-muted-foreground">
                        {s.events.map((e, idx) => (
                          <li key={idx}>{fmtDateTime(e.at)} · {titleCase(e.status)}{e.note && ` · ${e.note}`}</li>
                        ))}
                      </ol>
                    )}
                  </li>
                ))}
              </ul>
            </Panel>
          )}

          {o.returns.length > 0 && (
            <Panel title="Returns" actions={<Link href="/admin/returns" className="text-sm text-burgundy hover:underline">Returns queue</Link>}>
              <ul className="grid gap-3">
                {o.returns.map((r) => (
                  <li key={r.id} className="rounded-md border bg-paper p-3 text-sm">
                    <div className="flex items-center justify-between gap-2">
                      <span>{r.quantity} × {r.product_title} ({RETURN_REASONS[r.reason] ?? r.reason})</span>
                      <StatusBadge status={r.status} />
                    </div>
                    {r.details && <p className="mt-1 text-muted-foreground">{r.details}</p>}
                    {r.staff_note && <p className="mt-1 text-muted-foreground">Note to customer: {r.staff_note}</p>}
                  </li>
                ))}
              </ul>
            </Panel>
          )}

          <Panel title="Payments">
            {o.payments.length === 0 ? (
              <p className="text-sm text-muted-foreground">
                {o.payment_method === "cod" ? "Cash on delivery: collected by the courier." : "No payment attempts yet."}
              </p>
            ) : (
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
              <Link href={`/admin/customers/${o.customer.id}`} className="font-medium hover:text-burgundy">{o.customer.full_name ?? o.customer.email}</Link>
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
            {o.customer_note && <p className="mt-3 border-t pt-3 text-sm">Customer note: {o.customer_note}</p>}
          </Panel>
          <Panel
            title="Internal note"
            description="Staff only. Never shown to the customer."
            actions={canManage && noteDraft === null ? (
              <Button size="sm" variant="ghost" onClick={() => setNoteDraft(o.internal_note ?? "")}>Edit</Button>
            ) : undefined}
          >
            {noteDraft !== null ? (
              <form className="grid gap-2" onSubmit={(e) => { e.preventDefault(); note.mutate(noteDraft); }}>
                <Textarea value={noteDraft} onChange={(e) => setNoteDraft(e.target.value)} maxLength={4000} rows={4} aria-label="Internal note" className="bg-white" />
                <div className="flex justify-end gap-2">
                  <Button type="button" size="sm" variant="outline" onClick={() => setNoteDraft(null)}>Cancel</Button>
                  <Button size="sm" disabled={note.isPending}>Save</Button>
                </div>
              </form>
            ) : (
              <p className="text-sm whitespace-pre-line text-muted-foreground">{o.internal_note || "No note."}</p>
            )}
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
              {o.history.map((h, i) => (
                <li key={i} className="border-l-2 border-gold/40 pl-3">
                  <p>{titleCase(h.to_status)}</p>
                  <p className="text-xs text-muted-foreground">{fmtDateTime(h.created_at)}{h.actor_role && ` · by ${h.actor_role}`}</p>
                  {h.note && <p className="text-xs text-muted-foreground">{h.note}</p>}
                </li>
              ))}
            </ol>
          </Panel>
        </div>
      </div>

      <ActionDialog
        open={shipping}
        onOpenChange={setShipping}
        title="Record dispatch"
        description="Enter the courier and the tracking number from the courier's booking receipt. The customer is emailed the tracking details."
        submitLabel="Mark shipped"
        pending={ship.isPending}
        error={ship.error}
        onSubmit={(v) => ship.mutate(v)}
      >
        <Field label="Courier" name="carrier">
          <Input id="carrier" name="carrier" list="carrier-options" required minLength={2} maxLength={80} className="bg-white" />
          <datalist id="carrier-options">
            {carriers.data?.map((c) => <option key={c} value={c} />)}
          </datalist>
        </Field>
        <Field label="Tracking number" name="tracking_number" hint="Letters, numbers and dashes only.">
          <Input id="tracking_number" name="tracking_number" required minLength={3} maxLength={80} pattern="[A-Za-z0-9\-]+" className="bg-white font-mono" />
        </Field>
        <Field label="Tracking link (optional)" name="tracking_url">
          <Input id="tracking_url" name="tracking_url" type="url" pattern="https://.*" placeholder="https://" className="bg-white" />
        </Field>
        <Field label="Parcel weight in grams (optional)" name="weight_grams">
          <Input id="weight_grams" name="weight_grams" type="number" min={1} max={100000} className="bg-white" />
        </Field>
      </ActionDialog>

      <ActionDialog
        open={delivering}
        onOpenChange={setDelivering}
        title="Mark as delivered?"
        description={<>Only do this once the courier confirms delivery. The return window starts now{o.payment_method === "cod" ? " and the COD payment is recorded as collected" : ""}.</>}
        submitLabel="Mark delivered"
        pending={deliver.isPending}
        error={deliver.error}
        onSubmit={() => deliver.mutate()}
      />

      <ActionDialog
        open={cancelling}
        onOpenChange={setCancelling}
        title={`Cancel ${o.order_number}?`}
        description={<>Reserved stock is released{o.payment_method === "razorpay" ? " and the customer is refunded in full" : ""}. This cannot be undone.</>}
        submitLabel="Cancel order"
        destructive
        pending={cancel.isPending}
        error={cancel.error}
        onSubmit={(v) => cancel.mutate(v.reason)}
      >
        <Field label="Reason (shared with the customer)" name="reason">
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
        onSubmit={(v) => refund.mutate({ amount_paise: rupeesToPaise(v.amount), reason: v.reason })}
      >
        <Field label="Amount (₹)" name="amount">
          <Input id="amount" name="amount" type="number" min="1" step="0.01" max={refundable / 100} required className="h-10 bg-white" />
        </Field>
        <Field label="Reason" name="reason">
          <Input id="reason" name="reason" required minLength={3} maxLength={255} className="h-10 bg-white" placeholder="e.g. Goodwill for delayed delivery" />
        </Field>
      </ActionDialog>
    </>
  );
}
