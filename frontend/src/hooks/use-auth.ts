"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/lib/api/client";

export type Me = {
  id: string;
  email: string;
  full_name: string;
  phone: string | null;
  status: string;
  email_verified: boolean;
  roles: string[];
  permissions: string[];
  is_staff: boolean;
  seller_status: string | null;
  created_at: string;
};

export function useMe() {
  return useQuery({
    queryKey: ["me"],
    queryFn: async () => {
      try {
        return await api<Me>("/auth/me");
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) return null;
        throw e;
      }
    },
    staleTime: 60_000,
  });
}

export function useLogout() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api("/auth/logout", { method: "POST" }),
    onSettled: () => {
      qc.clear();
      window.location.href = "/";
    },
  });
}

export function hasPermission(me: Me | null | undefined, perm: string) {
  if (!me) return false;
  return me.roles.includes("super_admin") || me.permissions.includes(perm);
}
