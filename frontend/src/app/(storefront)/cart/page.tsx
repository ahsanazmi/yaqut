"use client";

import Image from "next/image";
import Link from "next/link";
import { Minus, Plus, ShoppingBag, Trash2 } from "lucide-react";
import { EmptyState, Spinner } from "@/components/dashboard/ui";
import { buttonVariants } from "@/components/ui/button";
import { useCart, useCartMutations } from "@/hooks/use-cart";
import { money } from "@/lib/format";

export default function CartPage() {
  const { data: cart, isLoading } = useCart();
  const { update, remove } = useCartMutations();

  if (isLoading) return <div className="flex min-h-[50vh] items-center justify-center"><Spinner /></div>;
  if (!cart?.item_count)
    return (
      <div className="mx-auto max-w-3xl px-4 py-16">
        <EmptyState icon={ShoppingBag} title="Your cart is empty" description="Discover handmade calligraphy from artists across India."
          action={<Link href="/shop" className={buttonVariants({ className: "rounded-full" })}>Start shopping</Link>} />
      </div>
    );

  return (
    <div className="mx-auto max-w-6xl px-4 py-10 md:px-8">
      <h1 className="display mb-8 text-4xl md:text-5xl">Your cart</h1>
      <div className="grid gap-10 lg:grid-cols-[1fr_340px]">
        <div className="grid gap-8">
          {cart.groups.map((g) => (
            <section key={g.seller_id} aria-label={`Items from ${g.store_name}`}>
              <p className="eyebrow mb-3">
                Shipped by <Link href={`/artists/${g.store_slug}`} className="text-ink hover:underline">{g.store_name}</Link>
              </p>
              <ul className="divide-y border-y">
                {g.items.map((l) => (
                  <li key={l.id} className="flex gap-4 py-5">
                    <Link href={`/p/${l.product_slug}`} className="relative aspect-[4/5] w-24 shrink-0 overflow-hidden bg-muted">
                      {l.image_url && <Image src={l.image_url} alt="" fill sizes="96px" className="object-cover" unoptimized />}
                    </Link>
                    <div className="flex min-w-0 flex-1 flex-col gap-1">
                      <div className="flex justify-between gap-3">
                        <Link href={`/p/${l.product_slug}`} className="display text-lg leading-tight hover:text-emerald">{l.product_title}</Link>
                        <span className="font-medium whitespace-nowrap">{money(l.line_total_paise)}</span>
                      </div>
                      {l.variant_title !== "Default" && <p className="text-sm text-muted-foreground">{l.variant_title}</p>}
                      {l.customization.map((c) => (
                        <p key={c.field_id} className="text-sm text-muted-foreground">
                          {c.label}: <span className={c.rtl ? "text-arabic text-base text-ink" : "text-ink"} dir={c.rtl ? "rtl" : undefined}>{c.value}</span>
                        </p>
                      ))}
                      {l.issues.map((i) => <p key={i} className="text-sm text-destructive">{i}</p>)}
                      <div className="mt-auto flex items-center gap-4 pt-2">
                        <div className="flex h-9 items-center border">
                          <button className="px-2.5" aria-label="Decrease quantity" disabled={l.quantity <= 1 || update.isPending} onClick={() => update.mutate({ id: l.id, quantity: l.quantity - 1 })}><Minus className="size-3.5" /></button>
                          <span className="w-7 text-center text-sm tabular-nums">{l.quantity}</span>
                          <button className="px-2.5" aria-label="Increase quantity" disabled={l.quantity >= l.max_quantity || update.isPending} onClick={() => update.mutate({ id: l.id, quantity: l.quantity + 1 })}><Plus className="size-3.5" /></button>
                        </div>
                        <span className="text-xs text-muted-foreground">{money(l.unit_price_paise)} each</span>
                        <button className="ml-auto text-muted-foreground hover:text-destructive" aria-label={`Remove ${l.product_title}`} onClick={() => remove.mutate(l.id)}><Trash2 className="size-4" /></button>
                      </div>
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
        <aside className="h-fit space-y-4 bg-ivory p-6 lg:sticky lg:top-28">
          <h2 className="display text-2xl">Summary</h2>
          <div className="flex justify-between text-sm"><span>Subtotal</span><span>{money(cart.subtotal_paise)}</span></div>
          <p className="text-xs text-muted-foreground">Shipping and discounts are calculated at checkout. Prices include taxes.</p>
          {cart.groups.length > 1 && (
            <p className="text-xs text-muted-foreground">Your order includes pieces from {cart.groups.length} artists; each ships separately.</p>
          )}
          {cart.has_issues && <p className="text-sm text-destructive">Some items need your attention before checkout.</p>}
          <Link href="/checkout" aria-disabled={cart.has_issues} className={buttonVariants({ className: `h-12 w-full rounded-none ${cart.has_issues ? "pointer-events-none opacity-50" : ""}` })}>
            Checkout
          </Link>
          <Link href="/shop" className="block text-center text-sm text-emerald hover:underline">Continue shopping</Link>
        </aside>
      </div>
    </div>
  );
}
