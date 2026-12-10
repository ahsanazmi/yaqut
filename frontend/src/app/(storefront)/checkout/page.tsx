"use client";

import Image from "next/image";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Banknote, CreditCard, Lock, MapPin, Plus, ShoppingBag, Tag, X } from "lucide-react";
import { EmptyState, ErrorState, Spinner } from "@/components/dashboard/ui";
import { AddressForm } from "@/components/storefront/address-form";
import { Button, buttonVariants } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { useMe } from "@/hooks/use-auth";
import { usePayOrder } from "@/hooks/use-orders";
import { api, ApiError, newIdempotencyKey } from "@/lib/api/client";
import { money } from "@/lib/format";
import type { Address, PlaceOrderResponse, Quote } from "@/lib/types";
import { cn } from "@/lib/utils";

type Method = "razorpay" | "cod";

export default function CheckoutPage() {
  const router = useRouter();
  const qc = useQueryClient();
  const { data: me } = useMe();
  const quote = useQuery({ queryKey: ["checkout-quote"], queryFn: () => api<Quote>("/checkout/quote") });
  const addresses = useQuery({ queryKey: ["addresses"], queryFn: () => api<Address[]>("/account/addresses") });
  const [chosenAddress, setAddressId] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [chosenMethod, setMethod] = useState<Method | null>(null);
  const [note, setNote] = useState("");
  const [code, setCode] = useState("");
  const { pay, paying } = usePayOrder();
  // One key per checkout attempt: a double click or network retry returns the same order.
  const idemKey = useRef<string | null>(null);

  // Defaults are derived, not stored: the saved default address and the first available method.
  const list = addresses.data ?? [];
  const addressId =
    (chosenAddress && list.some((a) => a.id === chosenAddress) ? chosenAddress : null) ??
    (list.find((a) => a.is_default_shipping) ?? list[0])?.id ??
    null;
  const q = quote.data;
  const methodAllowed = (m: Method | null) =>
    m === "razorpay" ? !!q?.online_payment_available : m === "cod" ? !!q?.cod_available : false;
  const method: Method | null = methodAllowed(chosenMethod)
    ? chosenMethod
    : q?.online_payment_available
      ? "razorpay"
      : q?.cod_available
        ? "cod"
        : null;

  const setQuote = (data: Quote) => qc.setQueryData(["checkout-quote"], data);
  const applyCoupon = useMutation({
    mutationFn: () => api<Quote>("/checkout/coupon", { method: "POST", body: { code: code.trim() } }),
    onSuccess: (data) => { setQuote(data); setCode(""); toast.success(`Coupon ${data.coupon_code} applied`); },
    onError: (e) => toast.error(e instanceof ApiError ? e.message : "Could not apply coupon"),
  });
  const removeCoupon = useMutation({
    mutationFn: () => api<Quote>("/checkout/coupon", { method: "DELETE" }),
    onSuccess: setQuote,
  });

  const place = useMutation({
    mutationFn: () =>
      api<PlaceOrderResponse>("/checkout/orders", {
        method: "POST",
        idempotencyKey: (idemKey.current ??= newIdempotencyKey()),
        body: { address_id: addressId, payment_method: method, note: note.trim() || null },
      }),
    onSuccess: async (res) => {
      qc.invalidateQueries({ queryKey: ["cart"] });
      qc.invalidateQueries({ queryKey: ["orders"] });
      idemKey.current = null;
      const target = `/account/orders/${res.order.order_number}?placed=1`;
      if (res.order.payment_method === "razorpay" && res.order.status === "pending_payment") {
        if (res.payment_error) toast.error(res.payment_error);
        else await pay(res.order.id, res.payment);
      }
      router.push(target);
    },
    onError: (e) => {
      if (e instanceof ApiError && e.code === "cart_has_issues") quote.refetch();
      toast.error(e instanceof ApiError ? e.message : "Could not place the order");
    },
  });

  if (quote.isLoading || addresses.isLoading) return <div className="flex min-h-[50vh] items-center justify-center"><Spinner /></div>;
  if (quote.isError) return <div className="mx-auto max-w-3xl px-4 py-16"><ErrorState error={quote.error} retry={() => quote.refetch()} /></div>;
  if (!q?.groups.length)
    return (
      <div className="mx-auto max-w-3xl px-4 py-16">
        <EmptyState icon={ShoppingBag} title="Nothing to check out" description="Your cart is empty."
          action={<Link href="/shop" className={buttonVariants({ className: "rounded-full" })}>Browse the shop</Link>} />
      </div>
    );

  const noPayment = !q.online_payment_available && !q.cod_available;
  const blocked = !addressId || !method || q.issues.length > 0 || noPayment || me?.email_verified === false;
  const busy = place.isPending || paying;

  return (
    <div className="mx-auto max-w-6xl px-4 py-10 md:px-8">
      <p className="eyebrow mb-2">Secure checkout</p>
      <h1 className="display mb-8 text-4xl md:text-5xl">Checkout</h1>

      {me?.email_verified === false && (
        <div className="mb-6 border border-gold/40 bg-gold/10 p-4 text-sm">
          Please verify <strong>{me.email}</strong> before placing an order. <Link href="/account" className="text-emerald underline">Resend the email</Link>
        </div>
      )}

      <div className="grid gap-10 lg:grid-cols-[1fr_380px]">
        <div className="grid gap-10">
          {/* 1 · Address */}
          <section aria-labelledby="addr-h">
            <div className="mb-4 flex items-center justify-between">
              <h2 id="addr-h" className="display text-2xl"><span className="text-gold">1.</span> Delivery address</h2>
              <Button variant="outline" size="sm" className="rounded-full" onClick={() => setAdding(true)}><Plus /> New address</Button>
            </div>
            {!addresses.data?.length ? (
              <button onClick={() => setAdding(true)} className="flex w-full flex-col items-center gap-2 border border-dashed bg-paper p-8 text-sm text-muted-foreground hover:border-emerald">
                <MapPin className="size-6 text-gold" /> Add a delivery address to continue
              </button>
            ) : (
              <div className="grid gap-3 sm:grid-cols-2" role="radiogroup" aria-label="Delivery address">
                {addresses.data.map((a) => (
                  <label key={a.id} className={cn("cursor-pointer border bg-card p-4 text-sm transition-colors", addressId === a.id ? "border-emerald ring-1 ring-emerald" : "hover:border-ink/30")}>
                    <input type="radio" name="address" className="sr-only" checked={addressId === a.id} onChange={() => setAddressId(a.id)} />
                    <span className="mb-1 flex items-center gap-2 font-medium">
                      {a.full_name}{a.label && <span className="text-xs font-normal text-muted-foreground">· {a.label}</span>}
                    </span>
                    <span className="block text-muted-foreground">
                      {[a.line1, a.line2, a.landmark].filter(Boolean).join(", ")}<br />{a.city}, {a.state} {a.postal_code}<br />{a.phone}
                    </span>
                  </label>
                ))}
              </div>
            )}
          </section>

          {/* 2 · Payment */}
          <section aria-labelledby="pay-h">
            <h2 id="pay-h" className="display mb-4 text-2xl"><span className="text-gold">2.</span> Payment</h2>
            <div className="grid gap-3" role="radiogroup" aria-label="Payment method">
              <PayOption
                id="razorpay" current={method} onSelect={setMethod} disabled={!q.online_payment_available}
                icon={CreditCard} title="Pay online" detail="UPI, cards, net banking and wallets via Razorpay"
                reason={q.online_payment_available ? null : "Online payment is not available right now"}
              />
              <PayOption
                id="cod" current={method} onSelect={setMethod} disabled={!q.cod_available}
                icon={Banknote} title="Cash on delivery" detail="Pay each artist's courier when your parcel arrives"
                reason={q.cod_available ? null : q.cod_reason}
              />
            </div>
            {noPayment && <p className="mt-3 text-sm text-destructive">No payment method is available at the moment. Please try again later.</p>}
          </section>

          {/* 3 · Review */}
          <section aria-labelledby="review-h">
            <h2 id="review-h" className="display mb-4 text-2xl"><span className="text-gold">3.</span> Review items</h2>
            <div className="grid gap-6">
              {q.groups.map((g) => (
                <div key={g.seller_id} className="border bg-card">
                  <div className="flex items-center justify-between border-b px-4 py-3 text-sm">
                    <span>Shipped by <Link href={`/artists/${g.store_slug}`} className="font-medium hover:underline">{g.store_name}</Link></span>
                    <span className="text-muted-foreground">{g.shipping_paise ? `Shipping ${money(g.shipping_paise)}` : "Free shipping"}</span>
                  </div>
                  <ul className="divide-y">
                    {g.items.map((l) => (
                      <li key={l.id} className="flex gap-4 p-4">
                        <div className="relative aspect-[4/5] w-16 shrink-0 overflow-hidden bg-muted">
                          {l.image_url && <Image src={l.image_url} alt="" fill sizes="64px" className="object-cover" unoptimized />}
                        </div>
                        <div className="min-w-0 flex-1 text-sm">
                          <p className="font-medium">{l.product_title}</p>
                          {l.variant_title !== "Default" && <p className="text-muted-foreground">{l.variant_title}</p>}
                          {l.customization.map((c) => (
                            <p key={c.field_id} className="text-muted-foreground">{c.label}: <span dir={c.rtl ? "rtl" : undefined} className={c.rtl ? "text-arabic text-ink" : "text-ink"}>{c.value}</span></p>
                          ))}
                          <p className="text-muted-foreground">Qty {l.quantity}</p>
                          {l.issues.map((i) => <p key={i} className="text-destructive">{i}</p>)}
                        </div>
                        <div className="text-right text-sm">
                          <p>{money(l.line_total_paise)}</p>
                          {l.discount_paise > 0 && <p className="text-emerald">−{money(l.discount_paise)}</p>}
                        </div>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
            <label className="mt-6 block text-sm">
              <span className="mb-1.5 block font-medium">Note for the artists (optional)</span>
              <Textarea value={note} onChange={(e) => setNote(e.target.value)} maxLength={1000} rows={3} placeholder="Gift message, delivery instructions…" />
            </label>
          </section>
        </div>

        {/* Summary */}
        <aside className="h-fit space-y-4 bg-ivory p-6 lg:sticky lg:top-28">
          <h2 className="display text-2xl">Order summary</h2>
          {q.coupon_code ? (
            <div className="flex items-center justify-between border border-emerald/30 bg-emerald/5 px-3 py-2 text-sm">
              <span className="flex items-center gap-2"><Tag className="size-4 text-emerald" /> {q.coupon_code}</span>
              <button aria-label="Remove coupon" onClick={() => removeCoupon.mutate()} className="text-muted-foreground hover:text-destructive"><X className="size-4" /></button>
            </div>
          ) : (
            <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); if (code.trim()) applyCoupon.mutate(); }}>
              <Input value={code} onChange={(e) => setCode(e.target.value.toUpperCase())} placeholder="Coupon code" aria-label="Coupon code" className="bg-white" />
              <Button type="submit" variant="outline" disabled={!code.trim() || applyCoupon.isPending}>Apply</Button>
            </form>
          )}
          {q.coupon_error && <p className="text-xs text-destructive">{q.coupon_error}</p>}
          <dl className="space-y-2 text-sm">
            <Row label="Subtotal" value={money(q.subtotal_paise)} />
            {q.discount_paise > 0 && <Row label="Discount" value={`−${money(q.discount_paise)}`} className="text-emerald" />}
            <Row label={`Shipping${q.groups.length > 1 ? ` (${q.groups.length} parcels)` : ""}`} value={q.shipping_paise ? money(q.shipping_paise) : "Free"} />
            <div className="gold-rule my-3" />
            <Row label="Total" value={money(q.total_paise)} className="text-base font-medium" />
            {q.tax_paise > 0 && <p className="text-xs text-muted-foreground">Includes {money(q.tax_paise)} GST</p>}
          </dl>
          {q.issues.length > 0 && (
            <div className="text-sm text-destructive">
              {q.issues.map((i) => <p key={i}>{i}</p>)}
              <Link href="/cart" className="underline">Update your cart</Link>
            </div>
          )}
          <Button className="h-12 w-full rounded-none" disabled={blocked || busy} onClick={() => place.mutate()}>
            {busy ? <Spinner className="size-4" /> : <Lock className="size-4" />}
            {method === "cod" ? "Place order" : `Pay ${money(q.total_paise)}`}
          </Button>
          <p className="text-center text-xs text-muted-foreground">
            {q.groups.length > 1 ? `You'll get one order with ${q.groups.length} parcels, one from each artist.` : "Payments are processed securely by Razorpay."}
          </p>
        </aside>
      </div>

      <Dialog open={adding} onOpenChange={setAdding}>
        <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-lg">
          <DialogHeader><DialogTitle>New address</DialogTitle></DialogHeader>
          <AddressForm submitLabel="Use this address" onSaved={(a) => {
            qc.invalidateQueries({ queryKey: ["addresses"] });
            setAddressId(a.id);
            setAdding(false);
          }} />
        </DialogContent>
      </Dialog>
    </div>
  );
}

function Row({ label, value, className }: { label: string; value: string; className?: string }) {
  return (
    <div className={cn("flex justify-between", className)}>
      <dt>{label}</dt>
      <dd className="tabular-nums">{value}</dd>
    </div>
  );
}

function PayOption({
  id, current, onSelect, disabled, icon: Icon, title, detail, reason,
}: {
  id: Method; current: Method | null; onSelect: (m: Method) => void; disabled: boolean;
  icon: React.ComponentType<{ className?: string }>; title: string; detail: string; reason: string | null;
}) {
  return (
    <label className={cn("flex items-start gap-4 border bg-card p-4 text-sm transition-colors",
      disabled ? "cursor-not-allowed opacity-60" : "cursor-pointer hover:border-ink/30",
      current === id && !disabled && "border-emerald ring-1 ring-emerald")}>
      <input type="radio" name="payment" className="sr-only" disabled={disabled} checked={current === id} onChange={() => onSelect(id)} />
      <Icon className="mt-0.5 size-5 text-emerald" />
      <span>
        <span className="block font-medium">{title}</span>
        <span className="block text-muted-foreground">{reason ?? detail}</span>
      </span>
    </label>
  );
}
