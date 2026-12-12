"use client";

import Link from "next/link";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell } from "lucide-react";
import { EmptyState, ErrorState, FilterTabs, LoadingRows } from "@/components/dashboard/ui";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api/client";
import { fmtDateTime } from "@/lib/format";
import type { AppNotification } from "@/lib/social-types";
import { cn } from "@/lib/utils";

export default function NotificationsPage() {
  const qc = useQueryClient();
  const [filter, setFilter] = useState<"" | "unread">("");
  const q = useQuery({
    queryKey: ["notifications", "page", filter],
    queryFn: () => api<AppNotification[]>("/notifications", { query: { limit: 100, unread: filter === "unread" || undefined } }),
  });
  const readAll = useMutation({ mutationFn: () => api("/notifications/read-all", { method: "POST" }), onSuccess: () => qc.invalidateQueries({ queryKey: ["notifications"] }) });
  const readOne = useMutation({ mutationFn: (id: string) => api(`/notifications/${id}/read`, { method: "POST" }), onSuccess: () => qc.invalidateQueries({ queryKey: ["notifications"] }) });
  const unread = q.data?.filter((n) => !n.read).length ?? 0;
  return (
    <div className="grid gap-6">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="display text-4xl">Notifications</h1>
          <p className="mt-1 text-sm text-muted-foreground">Orders, replies and messages. Important updates are also emailed to you.</p>
        </div>
        <Button variant="outline" size="sm" disabled={!unread || readAll.isPending} onClick={() => readAll.mutate()}>Mark all as read</Button>
      </header>
      <FilterTabs value={filter} onChange={(v) => setFilter(v)} options={[{ value: "", label: "All" }, { value: "unread", label: "Unread" }]} />
      {q.isLoading ? <LoadingRows /> : q.error ? <ErrorState error={q.error} retry={() => q.refetch()} /> : !q.data?.length ? (
        <EmptyState icon={Bell} title={filter ? "You're all caught up" : "No notifications yet"} />
      ) : (
        <ul className="divide-y border-y">
          {q.data.map((n) => {
            const content = (
              <>
                <span className="flex items-start justify-between gap-3">
                  <span className={cn("text-sm", !n.read && "font-semibold")}>{n.title}</span>
                  {!n.read && <span className="mt-1.5 size-2 shrink-0 rounded-full bg-burgundy" aria-label="Unread" />}
                </span>
                {n.body && <span className="mt-0.5 block text-sm text-muted-foreground">{n.body}</span>}
                <span className="mt-1 block text-xs text-muted-foreground">{fmtDateTime(n.created_at)}</span>
              </>
            );
            return (
              <li key={n.id}>
                {n.link ? (
                  <Link href={n.link} onClick={() => !n.read && readOne.mutate(n.id)} className="block px-2 py-4 hover:bg-muted/30">{content}</Link>
                ) : (
                  <button type="button" onClick={() => !n.read && readOne.mutate(n.id)} className="block w-full px-2 py-4 text-left hover:bg-muted/30">{content}</button>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
