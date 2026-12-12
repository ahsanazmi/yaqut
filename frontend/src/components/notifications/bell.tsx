"use client";

import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell } from "lucide-react";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { api } from "@/lib/api/client";
import { fmtDateTime } from "@/lib/format";
import { useMe } from "@/hooks/use-auth";
import { cn } from "@/lib/utils";

type N = { id: string; title: string; body: string; link: string | null; read: boolean; created_at: string };

export function NotificationBell() {
  const { data: me } = useMe();
  const qc = useQueryClient();
  const count = useQuery({
    queryKey: ["notifications", "count"],
    queryFn: () => api<{ count: number }>("/notifications/unread-count"),
    enabled: !!me,
    refetchInterval: 60_000,
  });
  const list = useQuery({
    queryKey: ["notifications", "list"],
    queryFn: () => api<N[]>("/notifications", { query: { limit: 15 } }),
    enabled: !!me,
  });
  const readAll = useMutation({
    mutationFn: () => api("/notifications/read-all", { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["notifications"] }),
  });
  const readOne = useMutation({
    mutationFn: (id: string) => api(`/notifications/${id}/read`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["notifications"] }),
  });
  if (!me) return null;
  const unread = count.data?.count ?? 0;

  return (
    <Popover>
      <PopoverTrigger
        className="relative rounded-full p-2 hover:bg-muted"
        aria-label={`Notifications${unread ? ` (${unread} unread)` : ""}`}
      >
        <Bell className="size-5" />
        {unread > 0 && (
          <span className="absolute -top-0.5 -right-0.5 flex size-4 items-center justify-center rounded-full bg-burgundy text-[10px] text-paper">
            {unread > 9 ? "9+" : unread}
          </span>
        )}
      </PopoverTrigger>
      <PopoverContent align="end" className="w-80 p-0">
        <div className="flex items-center justify-between border-b px-4 py-3">
          <span className="text-sm font-medium">Notifications</span>
          {unread > 0 && (
            <button className="text-xs text-burgundy hover:underline" onClick={() => readAll.mutate()}>
              Mark all read
            </button>
          )}
        </div>
        <div className="max-h-96 overflow-y-auto">
          {list.data?.length ? (
            list.data.map((n) => {
              const inner = (
                <>
                  <p className={cn("text-sm", !n.read && "font-medium")}>{n.title}</p>
                  {n.body && <p className="line-clamp-2 text-xs text-muted-foreground">{n.body}</p>}
                  <p className="mt-1 text-[11px] text-muted-foreground">{fmtDateTime(n.created_at)}</p>
                </>
              );
              const cls = cn("block border-b px-4 py-3 last:border-0 hover:bg-muted/50", !n.read && "bg-gold/5");
              return n.link ? (
                <Link key={n.id} href={n.link} className={cls} onClick={() => !n.read && readOne.mutate(n.id)}>
                  {inner}
                </Link>
              ) : (
                <div key={n.id} className={cls} onClick={() => !n.read && readOne.mutate(n.id)}>
                  {inner}
                </div>
              );
            })
          ) : (
            <p className="px-4 py-8 text-center text-sm text-muted-foreground">You&apos;re all caught up.</p>
          )}
        </div>
      </PopoverContent>
    </Popover>
  );
}
