"use client";

import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { toast } from "sonner";
import { Heart, Minus, Plus, ShieldCheck, Truck } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { useCartMutations } from "@/hooks/use-cart";
import { useWishlist } from "@/hooks/use-wishlist";
import { money } from "@/lib/format";
import type { Product } from "@/lib/types";
import { cn } from "@/lib/utils";

export function BuyBox({ product }: { product: Product }) {
  const router = useRouter();
  const { add } = useCartMutations();
  const wishlist = useWishlist();
  const variants = product.variants;
  const firstAvailable = variants.find((v) => v.in_stock) ?? variants[0];
  const [selected, setSelected] = useState<(string | null)[]>([firstAvailable?.option1 ?? null, firstAvailable?.option2 ?? null, firstAvailable?.option3 ?? null]);
  const [qty, setQty] = useState(1);
  const [custom, setCustom] = useState<Record<string, string>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});

  const variant = useMemo(
    () => variants.find((v) => product.options.every((_, i) => [v.option1, v.option2, v.option3][i] === selected[i])) ?? (product.options.length ? undefined : variants[0]),
    [variants, selected, product.options],
  );
  const extra = product.custom_fields.reduce((sum, f) => sum + (f.id && custom[f.id]?.trim() ? f.price_delta_paise : 0), 0);
  const available = variant?.available;
  // `available` is only disclosed per the product's stock display setting; `in_stock` is always given.
  const soldOut = !variant || !variant.in_stock;
  const maxQty = Math.min(20, available ?? 20);

  function isValueAvailable(optIdx: number, value: string) {
    return variants.some(
      (v) =>
        [v.option1, v.option2, v.option3][optIdx] === value &&
        product.options.every((_, i) => i === optIdx || [v.option1, v.option2, v.option3][i] === selected[i]) &&
        v.in_stock,
    );
  }

  function validate() {
    const errs: Record<string, string> = {};
    for (const f of product.custom_fields) {
      const v = (f.id && custom[f.id]?.trim()) || "";
      if (f.required && !v) errs[f.id!] = "Required";
      if (f.max_length && v.length > f.max_length) errs[f.id!] = `Max ${f.max_length} characters`;
    }
    setErrors(errs);
    return !Object.keys(errs).length;
  }

  async function addToCart(buyNow = false) {
    if (!variant || !validate()) return;
    const customization = Object.fromEntries(Object.entries(custom).filter(([, v]) => v.trim()));
    await add.mutateAsync({ variant_id: variant.id, quantity: qty, customization });
    if (buyNow) router.push("/checkout");
    else toast.success("Added to your cart", { action: { label: "View cart", onClick: () => router.push("/cart") } });
  }

  return (
    <div className="space-y-6">
      <div className="flex items-baseline gap-3">
        <span className="text-2xl font-medium">{money((variant?.price_paise ?? product.min_price_paise) + extra)}</span>
        {variant?.compare_at_price_paise && variant.compare_at_price_paise > variant.price_paise && (
          <>
            <span className="text-muted-foreground line-through">{money(variant.compare_at_price_paise)}</span>
            <span className="text-sm text-burgundy">Save {Math.round((1 - variant.price_paise / variant.compare_at_price_paise) * 100)}%</span>
          </>
        )}
      </div>
      <p className="-mt-4 text-xs text-muted-foreground">Inclusive of all taxes</p>

      {product.options.map((opt, i) => (
        <fieldset key={opt.name}>
          <legend className="mb-2 text-sm">
            {opt.name}: <span className="text-muted-foreground">{selected[i]}</span>
          </legend>
          <div className="flex flex-wrap gap-2">
            {opt.values.map((val) => {
              const ok = isValueAvailable(i, val);
              return (
                <button
                  key={val}
                  type="button"
                  aria-pressed={selected[i] === val}
                  onClick={() => setSelected(selected.map((s, j) => (j === i ? val : s)))}
                  className={cn(
                    "min-w-12 border px-4 py-2 text-sm transition-colors",
                    selected[i] === val ? "border-ink bg-ink text-paper" : "border-border hover:border-ink",
                    !ok && "text-muted-foreground line-through decoration-1",
                  )}
                >
                  {val}
                </button>
              );
            })}
          </div>
        </fieldset>
      ))}

      {product.custom_fields.map((f) => (
        <div key={f.id} className="grid gap-1.5">
          <label htmlFor={`cf-${f.id}`} className="text-sm">
            {f.label} {f.required && <span className="text-destructive">*</span>}
            {f.price_delta_paise > 0 && <span className="text-muted-foreground"> (+{money(f.price_delta_paise)})</span>}
          </label>
          {f.field_type === "select" ? (
            <select id={`cf-${f.id}`} className="h-11 border bg-white px-3" value={custom[f.id!] ?? ""} onChange={(e) => setCustom({ ...custom, [f.id!]: e.target.value })}>
              <option value="">Choose…</option>
              {f.choices.map((c) => <option key={c}>{c}</option>)}
            </select>
          ) : f.field_type === "textarea" ? (
            <Textarea id={`cf-${f.id}`} dir={f.rtl ? "rtl" : "auto"} maxLength={f.max_length ?? 500} className={cn("bg-white", f.rtl && "text-arabic text-xl")} value={custom[f.id!] ?? ""} onChange={(e) => setCustom({ ...custom, [f.id!]: e.target.value })} />
          ) : (
            <Input id={`cf-${f.id}`} dir={f.rtl ? "rtl" : "auto"} maxLength={f.max_length ?? (f.field_type === "dimensions" ? 40 : 200)} placeholder={f.field_type === "dimensions" ? "e.g. 60 × 90 cm" : undefined} className={cn("h-11 bg-white", f.rtl && "text-arabic text-xl")} value={custom[f.id!] ?? ""} onChange={(e) => setCustom({ ...custom, [f.id!]: e.target.value })} />
          )}
          {f.help_text && <p className="text-xs text-muted-foreground">{f.help_text}</p>}
          {errors[f.id!] && <p className="text-xs text-destructive">{errors[f.id!]}</p>}
        </div>
      ))}

      <div className="flex flex-wrap items-center gap-3">
        <div className="flex h-12 items-center border">
          <button type="button" className="px-3" aria-label="Decrease quantity" onClick={() => setQty(Math.max(1, qty - 1))}><Minus className="size-4" /></button>
          <span className="w-8 text-center tabular-nums" aria-live="polite">{qty}</span>
          <button type="button" className="px-3" aria-label="Increase quantity" disabled={qty >= maxQty} onClick={() => setQty(Math.min(maxQty, qty + 1))}><Plus className="size-4" /></button>
        </div>
        <Button className="h-12 flex-1 rounded-none text-sm tracking-wide" disabled={soldOut || add.isPending} onClick={() => addToCart(false)}>
          {soldOut ? "Sold out" : "Add to cart"}
        </Button>
        <button type="button" onClick={() => wishlist.toggle(product.id)} className="flex size-12 items-center justify-center border" aria-label="Save to wishlist" aria-pressed={wishlist.has(product.id)}>
          <Heart className={cn("size-5", wishlist.has(product.id) && "fill-burgundy text-burgundy")} />
        </button>
      </div>
      {!soldOut && (
        <Button variant="outline" className="h-12 w-full rounded-none border-ink" disabled={add.isPending} onClick={() => addToCart(true)}>
          Buy now
        </Button>
      )}
      {available !== null && available !== undefined && available > 0 && (product.stock_display === "exact" || available <= 3) && (
        <p className="text-sm text-[#7a5d26]">{product.stock_display === "exact" && available > 3 ? `${available} in stock` : `Only ${available} left`}</p>
      )}
      <ul className="grid gap-2 text-sm text-muted-foreground">
        <li className="flex items-center gap-2"><Truck className="size-4 text-gold" /> {product.shipping_note || "Packed with care and shipped from Aligarh with tracking"}</li>
        <li className="flex items-center gap-2"><ShieldCheck className="size-4 text-gold" /> Secure checkout · prices include applicable taxes</li>
      </ul>
    </div>
  );
}
