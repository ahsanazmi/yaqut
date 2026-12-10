"use client";

import type { Product } from "@/lib/types";

/** Reviews arrive in Phase 10; this anchor keeps the rating link working. */
export function ProductReviews({ product }: { product: Product }) {
  return <div id="reviews" data-product={product.id} />;
}
