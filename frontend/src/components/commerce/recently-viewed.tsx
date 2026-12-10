"use client";

import { useMemo, useSyncExternalStore } from "react";
import { useQuery } from "@tanstack/react-query";
import { ProductRail } from "@/components/commerce/product-rail";
import { api } from "@/lib/api/client";
import { recentlyViewedSnapshot, subscribeRecentlyViewed } from "@/lib/recently-viewed";
import type { ProductCard } from "@/lib/types";

export function RecentlyViewed({ exclude, title = "Recently viewed" }: { exclude?: string; title?: string }) {
  const raw = useSyncExternalStore(subscribeRecentlyViewed, recentlyViewedSnapshot, () => "[]");
  const ids = useMemo(() => {
    try {
      return (JSON.parse(raw) as string[]).filter((i) => i !== exclude);
    } catch {
      return [];
    }
  }, [raw, exclude]);
  const q = useQuery({
    queryKey: ["recently-viewed", ids],
    queryFn: () => api<ProductCard[]>("/products/by-ids", { query: { ids } }),
    enabled: ids.length > 0,
  });
  if (!q.data?.length) return null;
  return <ProductRail title={title} products={q.data} />;
}
