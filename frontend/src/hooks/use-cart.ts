"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api, ApiError } from "@/lib/api/client";

export type CartLine = {
  id: string;
  product_id: string;
  product_slug: string;
  product_title: string;
  variant_id: string;
  variant_title: string;
  sku: string;
  image_url: string | null;
  store_name: string;
  store_slug: string;
  seller_id: string;
  quantity: number;
  unit_price_paise: number;
  compare_at_price_paise: number | null;
  line_total_paise: number;
  customization: { field_id: string; label: string; value: string; rtl: boolean }[];
  available: number | null;
  max_quantity: number;
  issues: string[];
};

export type Cart = {
  id: string | null;
  groups: { seller_id: string; store_name: string; store_slug: string; items: CartLine[]; subtotal_paise: number }[];
  item_count: number;
  subtotal_paise: number;
  has_issues: boolean;
  coupon_code: string | null;
};

export function useCart() {
  return useQuery({ queryKey: ["cart"], queryFn: () => api<Cart>("/cart"), staleTime: 15_000 });
}

function onError(e: unknown) {
  toast.error(e instanceof ApiError ? e.message : "Something went wrong");
}

export function useCartMutations() {
  const qc = useQueryClient();
  const set = (c: Cart) => qc.setQueryData(["cart"], c);
  const add = useMutation({
    mutationFn: (body: { variant_id: string; quantity: number; customization?: Record<string, string> }) =>
      api<Cart>("/cart/items", { method: "POST", body }),
    onSuccess: set,
    onError,
  });
  const update = useMutation({
    mutationFn: ({ id, quantity }: { id: string; quantity: number }) =>
      api<Cart>(`/cart/items/${id}`, { method: "PATCH", body: { quantity } }),
    onSuccess: set,
    onError,
  });
  const remove = useMutation({
    mutationFn: (id: string) => api<Cart>(`/cart/items/${id}`, { method: "DELETE" }),
    onSuccess: set,
    onError,
  });
  return { add, update, remove };
}
