"use client";

import Image from "next/image";
import Link from "next/link";
import { Heart, Star } from "lucide-react";
import { useWishlist } from "@/hooks/use-wishlist";
import { money } from "@/lib/format";
import type { ProductCard as Card } from "@/lib/types";
import { cn } from "@/lib/utils";

export function ProductCard({ product, className, priority }: { product: Card; className?: string; priority?: boolean }) {
  const wishlist = useWishlist();
  const saved = wishlist.has(product.id);
  const discount =
    product.compare_at_price_paise && product.compare_at_price_paise > product.price_paise
      ? Math.round((1 - product.price_paise / product.compare_at_price_paise) * 100)
      : 0;
  return (
    <article className={cn("group relative flex flex-col", className)}>
      <Link href={`/p/${product.slug}`} className="relative block aspect-[4/5] overflow-hidden bg-muted">
        {product.image_url ? (
          <Image
            src={product.image_url}
            alt={product.image_alt ?? product.title}
            fill
            sizes="(max-width: 640px) 50vw, (max-width: 1024px) 33vw, 20vw"
            className="object-cover transition-transform duration-700 ease-out group-hover:scale-[1.04]"
            priority={priority}
            unoptimized
          />
        ) : (
          <div className="flex h-full items-center justify-center text-arabic text-4xl text-gold/50">ﷺ</div>
        )}
        {!product.in_stock && (
          <span className="absolute top-3 left-3 bg-paper/90 px-2 py-0.5 text-[11px] tracking-wide uppercase">Sold out</span>
        )}
        {product.in_stock && discount > 0 && (
          <span className="absolute top-3 left-3 bg-emerald px-2 py-0.5 text-[11px] text-paper">−{discount}%</span>
        )}
      </Link>
      <button
        type="button"
        onClick={() => wishlist.toggle(product.id)}
        aria-label={saved ? "Remove from wishlist" : "Save to wishlist"}
        aria-pressed={saved}
        className="absolute top-3 right-3 rounded-full bg-paper/90 p-2 shadow-sm transition hover:scale-105"
      >
        <Heart className={cn("size-4", saved ? "fill-emerald text-emerald" : "text-ink/70")} />
      </button>
      <div className="mt-3 space-y-1">
        <Link href={`/p/${product.slug}`} className="display line-clamp-1 text-lg leading-tight hover:text-emerald">
          {product.title}
        </Link>
        {product.store_name && (
          <Link href={`/artists/${product.store_slug}`} className="block text-xs text-muted-foreground hover:text-ink">
            by {product.store_name}
          </Link>
        )}
        <div className="flex items-center gap-2 text-sm">
          <span className="font-medium">{money(product.price_paise)}</span>
          {discount > 0 && <span className="text-xs text-muted-foreground line-through">{money(product.compare_at_price_paise)}</span>}
          {product.rating_count > 0 && (
            <span className="ml-auto flex items-center gap-1 text-xs text-muted-foreground">
              <Star className="size-3 fill-gold text-gold" /> {product.rating_avg.toFixed(1)}
            </span>
          )}
        </div>
      </div>
    </article>
  );
}
