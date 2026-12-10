"use client";

import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ProductRail } from "@/components/commerce/product-rail";
import { api } from "@/lib/api/client";
import { getRecentlyViewed } from "@/lib/recently-viewed";
import type { ProductCard } from "@/lib/types";

export function RecentlyViewed({ exclude, title = "Recently viewed" }: { exclude?: string; title?: string }) {
  const [ids, setIds] = useState<string[]>([]);
  useEffect(() => setIds(getRecentlyViewed(exclude)), [exclude]);
  const q = useQuery({
    queryKey: ["recently-viewed", ids],
    queryFn: () => api<ProductCard[]>("/products/by-ids", { query: { ids } }),
    enabled: ids.length > 0,
  });
  if (!q.data?.length) return null;
  return <ProductRail title={title} products={q.data} />;
}
