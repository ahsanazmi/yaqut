"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, MessageSquare, Send } from "lucide-react";
import { errorMessage } from "@/components/dashboard/action-dialog";
import { EmptyState, ErrorState, LoadingRows } from "@/components/dashboard/ui";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { api } from "@/lib/api/client";
import { fmtDateTime } from "@/lib/format";
import type { Conversation, Thread } from "@/lib/social-types";
import type { Paged } from "@/lib/types";
import { cn } from "@/lib/utils";

type Viewer = "customer" | "staff";

function counterpart(c: Conversation, viewer: Viewer) {
  if (viewer === "customer") return c.subject;
  return c.customer?.name || c.customer?.email || "Customer";
}

function ThreadView({ basePath, id, viewer, onBack }: { basePath: string; id: string; viewer: Viewer; onBack: () => void }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["inbox", basePath, "thread", id], queryFn: () => api<Thread>(`${basePath}/${id}`), refetchInterval: 15_000 });
  const [text, setText] = useState("");
  const end = useRef<HTMLDivElement>(null);
  const count = q.data?.messages.length ?? 0;
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [count]);
  useEffect(() => {
    if (q.data) {
      qc.invalidateQueries({ queryKey: ["inbox", basePath, "list"] });
      qc.invalidateQueries({ queryKey: ["notifications"] });
    }
  }, [q.dataUpdatedAt, q.data, qc, basePath]);
  const send = useMutation({
    mutationFn: (body: string) => api<Thread>(`${basePath}/${id}`, { method: "POST", body: { body } }),
    onSuccess: (t) => {
      qc.setQueryData(["inbox", basePath, "thread", id], t);
      qc.invalidateQueries({ queryKey: ["inbox", basePath, "list"] });
      setText("");
    },
  });
  const setStatus = useMutation({
    mutationFn: (status: "open" | "closed") => api<Thread>(`${basePath}/${id}/status`, { method: "POST", query: { status } }),
    onSuccess: (t) => {
      qc.setQueryData(["inbox", basePath, "thread", id], t);
      qc.invalidateQueries({ queryKey: ["inbox", basePath, "list"] });
    },
  });
  if (q.isLoading) return <div className="p-5"><LoadingRows rows={4} /></div>;
  if (q.error || !q.data) return <div className="p-5"><ErrorState error={q.error} retry={() => q.refetch()} /></div>;
  const t = q.data;
  const mine = viewer;
  return (
    <div className="flex h-full min-h-[28rem] flex-col">
      <header className="flex items-start gap-3 border-b px-5 py-3">
        <button type="button" onClick={onBack} className="mt-1 md:hidden" aria-label="Back to conversations"><ArrowLeft className="size-4" /></button>
        <div className="min-w-0 flex-1">
          <p className="font-medium">{viewer === "staff" ? counterpart(t, viewer) : "YAQUT support"}</p>
          <p className="truncate text-xs text-muted-foreground">
            {t.subject}
            {viewer === "staff" && t.customer && <> · {t.customer.email}</>}
            {t.product && <> · <Link href={`/p/${t.product.slug}`} className="hover:text-burgundy">{t.product.title}</Link></>}
            {t.order && (
              <>
                {" · "}
                <Link
                  href={viewer === "staff" ? `/admin/orders/${t.order.id}` : `/account/orders/${t.order.order_number}`}
                  className="hover:text-burgundy"
                >
                  {t.order.order_number}
                </Link>
              </>
            )}
          </p>
        </div>
        {viewer === "staff" && (
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={setStatus.isPending}
            onClick={() => setStatus.mutate(t.status === "open" ? "closed" : "open")}
          >
            {t.status === "open" ? "Close" : "Reopen"}
          </Button>
        )}
      </header>
      <div className="flex-1 space-y-3 overflow-y-auto bg-paper/60 px-5 py-4" aria-live="polite">
        {t.messages.map((m) => {
          const own = m.sender_role === mine;
          return (
            <div key={m.id} className={cn("flex", own ? "justify-end" : "justify-start")}>
              <div className={cn("max-w-[80%] rounded-2xl px-4 py-2 text-sm shadow-sm", own ? "rounded-br-sm bg-burgundy text-paper" : "rounded-bl-sm border bg-card")}>
                {!own && <p className="mb-0.5 text-[10px] uppercase tracking-wider opacity-70">{m.sender_role === "staff" ? "YAQUT" : "Customer"}</p>}
                <p className="whitespace-pre-line">{m.body}</p>
                <p className={cn("mt-1 flex items-center gap-1 text-[10px]", own ? "text-paper/70" : "text-muted-foreground")}>
                  {fmtDateTime(m.created_at)}
                </p>
              </div>
            </div>
          );
        })}
        <div ref={end} />
      </div>
      {(
        <form
          className="border-t p-3"
          onSubmit={(e) => { e.preventDefault(); if (text.trim()) send.mutate(text.trim()); }}
        >
          <div className="flex items-end gap-2">
            <Textarea
              aria-label="Write a message"
              value={text}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && text.trim()) send.mutate(text.trim()); }}
              rows={2}
              maxLength={2000}
              placeholder="Write a message… (Ctrl+Enter to send)"
              className="min-h-0 flex-1 resize-none bg-white"
            />
            <Button type="submit" disabled={!text.trim() || send.isPending} aria-label="Send"><Send /></Button>
          </div>
          {send.error && <p className="mt-1 text-xs text-destructive" role="alert">{errorMessage(send.error)}</p>}
          <p className="mt-1 text-[11px] text-muted-foreground">
            {viewer === "staff"
              ? "Replies are sent as YAQUT. The customer is notified, and emailed for the first unread reply."
              : "Please don't share card or bank details in messages."}
          </p>
        </form>
      )}
    </div>
  );
}

/** Two-pane inbox: customers talk to YAQUT; staff answer from the admin. */
export function Inbox({ basePath, viewer, emptyHint }: { basePath: string; viewer: Viewer; emptyHint?: string }) {
  const router = useRouter();
  const params = useSearchParams();
  const selected = params.get("c");
  const list = useQuery({
    queryKey: ["inbox", basePath, "list"],
    queryFn: () => api<Paged<Conversation>>(basePath, { query: { page_size: 50 } }),
    refetchInterval: 30_000,
  });
  const select = (id: string | null) => router.replace(id ? `?c=${id}` : "?", { scroll: false });

  if (list.isLoading) return <LoadingRows rows={5} />;
  if (list.error) return <ErrorState error={list.error} retry={() => list.refetch()} />;
  if (!list.data?.items.length) return <EmptyState icon={MessageSquare} title="No conversations yet" description={emptyHint} />;
  return (
    <div className="grid overflow-hidden rounded-lg border bg-card md:grid-cols-[18rem_1fr]">
      <ul className={cn("max-h-[36rem] divide-y overflow-y-auto border-r", selected && "hidden md:block")} aria-label="Conversations">
        {list.data.items.map((c) => (
          <li key={c.id}>
            <button
              type="button"
              onClick={() => select(c.id)}
              aria-current={selected === c.id}
              className={cn("grid w-full gap-0.5 px-4 py-3 text-left text-sm hover:bg-muted/40", selected === c.id && "bg-paper")}
            >
              <span className="flex items-center justify-between gap-2">
                <span className={cn("truncate", c.unread > 0 && "font-semibold")}>{counterpart(c, viewer)}</span>
                {c.status === "closed" && <span className="text-[10px] text-muted-foreground">closed</span>}
                {c.unread > 0 && <span className="rounded-full bg-burgundy px-1.5 text-[10px] text-paper">{c.unread}</span>}
              </span>
              <span className="truncate text-xs text-muted-foreground">{c.subject}</span>
              <span className="truncate text-xs text-muted-foreground/80">{c.last_message_preview}</span>
            </button>
          </li>
        ))}
      </ul>
      <div className={cn(!selected && "hidden md:block")}>
        {selected ? (
          <ThreadView key={selected} basePath={basePath} id={selected} viewer={viewer} onBack={() => select(null)} />
        ) : (
          <div className="flex h-full min-h-[28rem] items-center justify-center p-6 text-sm text-muted-foreground">Choose a conversation</div>
        )}
      </div>
    </div>
  );
}
