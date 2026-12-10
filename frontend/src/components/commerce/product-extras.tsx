"use client";

import { useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { ProductRail } from "@/components/commerce/product-rail";
import { RecentlyViewed } from "@/components/commerce/recently-viewed";
import { ProductReviews } from "@/components/commerce/product-reviews";
import { api } from "@/lib/api/client";
import { pushRecentlyViewed } from "@/lib/recently-viewed";
import type { Product, ProductCard } from "@/lib/types";

export function ProductExtras({ product }: { product: Product }) {
  useEffect(() => {
    pushRecentlyViewed(product.id);
    api(`/products/${product.slug}/view`, { method: "POST" }).catch(() => {});
  }, [product.id, product.slug]);
  const related = useQuery({
    queryKey: ["related", product.slug],
    queryFn: () => api<ProductCard[]>(`/products/${product.slug}/related`),
  });
  return (
    <>
      <ProductReviews product={product} />
      <ProductRail title="You may also like" products={related.data ?? []} />
      <RecentlyViewed exclude={product.id} />
    </>
  );
}
