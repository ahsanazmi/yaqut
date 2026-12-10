"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { api } from "@/lib/api/client";
import { useMe } from "@/hooks/use-auth";

export function useWishlist() {
  const { data: me } = useMe();
  const qc = useQueryClient();
  const router = useRouter();
  const ids = useQuery({
    queryKey: ["wishlist", "ids"],
    queryFn: () => api<string[]>("/wishlist/ids"),
    enabled: !!me,
  });
  const toggle = useMutation({
    mutationFn: async (productId: string) => {
      const has = ids.data?.includes(productId);
      await api(`/wishlist/${productId}`, { method: has ? "DELETE" : "PUT" });
      return !has;
    },
    onSuccess: (added) => {
      qc.invalidateQueries({ queryKey: ["wishlist"] });
      toast.success(added ? "Saved to your wishlist" : "Removed from wishlist");
    },
  });
  return {
    has: (id: string) => !!ids.data?.includes(id),
    toggle: (id: string) => {
      if (!me) {
        router.push(`/login?next=${encodeURIComponent(window.location.pathname)}`);
        return;
      }
      toggle.mutate(id);
    },
  };
}
