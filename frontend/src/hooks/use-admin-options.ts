"use client";

import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api/client";
import type { Category } from "@/lib/types";

export function useCategoryOptions(enabled = true) {
  return useQuery({
    queryKey: ["admin", "categories"],
    queryFn: () => api<Category[]>("/admin/categories"),
    enabled,
    staleTime: 60_000,
  });
}
