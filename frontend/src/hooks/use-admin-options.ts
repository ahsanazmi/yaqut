"use client";

import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api/client";
import type { Category, Paged } from "@/lib/types";

/** Approved sellers for pickers (first 100 by recency; enough for a launch-stage marketplace). */
export function useSellerOptions(enabled = true) {
  return useQuery({
    queryKey: ["admin", "seller-options"],
    queryFn: async () => {
      const page = await api<Paged<{ id: string; shop_name: string | null; legal_name: string }>>("/admin/sellers", {
        query: { status: "approved", page_size: 100 },
      });
      return page.items.map((s) => ({ id: s.id, name: s.shop_name ?? s.legal_name }));
    },
    enabled,
    staleTime: 60_000,
  });
}

export function useCategoryOptions(enabled = true) {
  return useQuery({
    queryKey: ["admin", "categories"],
    queryFn: () => api<Category[]>("/admin/categories"),
    enabled,
    staleTime: 60_000,
  });
}
