"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Eye, EyeOff, MessageSquareReply, Search, ShieldCheck, Star, X } from "lucide-react";
import { ActionDialog } from "@/components/dashboard/action-dialog";
import { EmptyState, ErrorState, FilterTabs, LoadingRows, NativeSelect, PageHeader, Pagination } from "@/components/dashboard/ui";
import { Field } from "@/components/form";
import { ReviewRow } from "@/components/reviews/review-row";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { api } from "@/lib/api/client";
import { fmtDateTime } from "@/lib/format";
import { REPORT_REASONS, type Review } from "@/lib/social-types";
import type { Paged } from "@/lib/types";

type Tab = "reported" | "unreplied" | "published" | "hidden";

export default function AdminReviewsPage() {
  const qc = useQueryClient();
  const [tab, setTab] = useState<Tab | "">("reported");
  const [page, setPage] = useState(1);
  const [rating, setRating] = useState("");
  const [search, setSearch] = useState("");
  const [hiding, setHiding] = useState<Review | null>(null);
  const [replying, setReplying] = useState<Review | null>(null);
  const q = useQuery({
    queryKey: ["admin-reviews", tab, page, rating, search],
    queryFn: () => api<Paged<Review>>("/admin/reviews", {
      query: {
        page, page_size: 20,
        reported: tab === "reported" || undefined,
        unreplied: tab === "unreplied" || undefined,
        status: tab === "published" || tab === "hidden" ? tab : undefined,
        rating: rating || undefined,
        q: search || undefined,
      },
    }),
  });
  const refresh = () => qc.invalidateQueries({ queryKey: ["admin-reviews"] });
  const act = useMutation({
    mutationFn: ({ path, method = "POST", body }: { path: string; method?: string; body?: unknown }) => api(`/admin/reviews/${path}`, { method, body }),
    onSuccess: (_d, v) => { refresh(); toast.success(v.path.endsWith("publish") ? "Review restored" : v.path.endsWith("dismiss-reports") ? "Reports dismissed" : "Done"); },
    onError: (e) => toast.error(e.message),
  });
  const hide = useMutation({
    mutationFn: ({ id, note }: { id: string; note: string }) => api(`/admin/reviews/${id}/hide`, { method: "POST", body: { note } }),
    onSuccess: () => { refresh(); setHiding(null); toast.success("Review hidden; the author was notified"); },
  });
  const reply = useMutation({
    mutationFn: ({ id, body }: { id: string; body: string }) => api(`/admin/reviews/${id}/reply`, { method: "PUT", body: { body } }),
    onSuccess: () => { refresh(); setReplying(null); toast.success("Reply published"); },
  });
  const removeReply = useMutation({
    mutationFn: (id: string) => api(`/admin/reviews/${id}/reply`, { method: "DELETE" }),
    onSuccess: () => { refresh(); setReplying(null); toast.success("Reply removed"); },
    onError: (e) => toast.error(e.message),
  });

  return (
    <>
      <PageHeader title="Reviews & reports" description="Reviews come only from customers with delivered orders. Reply publicly as YAQUT, and hide only reviews that break the guidelines (abuse, spam, personal data, off-topic). Negative but honest reviews stay published." />
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <FilterTabs value={tab} onChange={(v) => { setTab(v); setPage(1); }}
          options={[{ value: "reported", label: "Reported" }, { value: "unreplied", label: "Awaiting reply" }, { value: "", label: "All" }, { value: "published", label: "Published" }, { value: "hidden", label: "Hidden" }]} />
        <NativeSelect aria-label="Rating" value={rating} onChange={(e) => { setRating(e.target.value); setPage(1); }} className="w-32">
          <option value="">Any rating</option>
          {[5, 4, 3, 2, 1].map((r) => <option key={r} value={r}>{r} star{r > 1 ? "s" : ""}</option>)}
        </NativeSelect>
        <form className="relative" onSubmit={(e) => { e.preventDefault(); setSearch(String(new FormData(e.currentTarget).get("q") ?? "").trim()); setPage(1); }}>
          <Search className="absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input name="q" placeholder="Search text or product" className="h-9 w-64 bg-white pl-8" />
        </form>
      </div>
      {q.isLoading ? <LoadingRows /> : q.error ? <ErrorState error={q.error} retry={() => q.refetch()} /> : !q.data?.items.length ? (
        <EmptyState icon={tab === "reported" ? ShieldCheck : Star} title={tab === "reported" ? "No open reports" : tab === "unreplied" ? "Every review has a reply" : "No reviews match"} description={tab === "reported" || tab === "unreplied" ? "The queue is clear." : undefined} />
      ) : (
        <>
          <ul className="divide-y border-y bg-card px-4">
            {q.data.items.map((r) => (
              <ReviewRow key={r.id} review={r}
                actions={<>
                  {r.status === "published" && (
                    <Button size="sm" variant="outline" onClick={() => { reply.reset(); setReplying(r); }}>
                      <MessageSquareReply /> {r.reply ? "Edit reply" : "Reply"}
                    </Button>
                  )}
                  {r.status === "published" ? (
                    <Button size="sm" variant="destructive" onClick={() => { hide.reset(); setHiding(r); }}><EyeOff /> Hide</Button>
                  ) : (
                    <Button size="sm" variant="outline" disabled={act.isPending} onClick={() => act.mutate({ path: `${r.id}/publish` })}><Eye /> Restore</Button>
                  )}
                  {!!r.open_reports && <Button size="sm" variant="ghost" disabled={act.isPending} onClick={() => act.mutate({ path: `${r.id}/dismiss-reports` })}>Dismiss reports</Button>}
                </>}
                imageAction={(imageId) => (
                  <button type="button" aria-label="Remove photo" title="Remove photo" disabled={act.isPending}
                    onClick={() => confirm("Remove this photo permanently?") && act.mutate({ path: `${r.id}/images/${imageId}`, method: "DELETE" })}
                    className="rounded-full bg-black/60 p-0.5 text-paper hover:bg-destructive">
                    <X className="size-3" />
                  </button>
                )}
              >
                {!!r.reports?.length && (
                  <ul className="mt-3 grid gap-1 rounded-lg bg-destructive/5 p-3 text-xs">
                    {r.reports.map((rep) => (
                      <li key={rep.id} className={rep.status === "open" ? "" : "text-muted-foreground line-through"}>
                        <span className="font-medium">{REPORT_REASONS[rep.reason] ?? rep.reason}</span>
                        {rep.details && <> · “{rep.details}”</>} · {rep.reporter_email} · {fmtDateTime(rep.created_at)}
                      </li>
                    ))}
                  </ul>
                )}
              </ReviewRow>
            ))}
          </ul>
          <Pagination page={page} pageSize={20} total={q.data.total} onPage={setPage} />
        </>
      )}

      <ActionDialog open={!!replying} onOpenChange={(v) => !v && setReplying(null)} wide
        title={replying?.reply ? "Edit YAQUT reply" : "Reply as YAQUT"}
        description="Shown publicly under the review. The customer is notified the first time you reply. Keep it courteous; never share order or contact details here."
        submitLabel="Publish reply" pending={reply.isPending} error={reply.error}
        onSubmit={(v) => replying && reply.mutate({ id: replying.id, body: v.body.trim() })}>
        {replying && (
          <blockquote className="rounded-md border-l-2 border-gold bg-paper p-3 text-sm text-muted-foreground">
            {"★".repeat(replying.rating)} {replying.title && <span className="font-medium text-ink">{replying.title}. </span>}{replying.body}
          </blockquote>
        )}
        <Field label="Reply" name="body">
          <Textarea id="body" name="body" key={replying?.id} rows={5} required minLength={2} maxLength={1500} defaultValue={replying?.reply ?? ""} className="bg-white" />
        </Field>
        {replying?.reply && (
          <Button type="button" variant="ghost" size="sm" className="justify-self-start text-destructive" disabled={removeReply.isPending}
            onClick={() => confirm("Remove this reply?") && removeReply.mutate(replying.id)}>
            Remove reply
          </Button>
        )}
      </ActionDialog>

      <ActionDialog open={!!hiding} onOpenChange={(v) => !v && setHiding(null)} title="Hide review" description="The review disappears from the storefront and ratings are recalculated. The author sees your note." submitLabel="Hide review" destructive pending={hide.isPending} error={hide.error}
        onSubmit={(v) => hiding && hide.mutate({ id: hiding.id, note: v.note })}>
        <Field label="Note to the author" name="note" hint="e.g. “Contains a phone number” or “Not about this product”.">
          <Textarea id="note" name="note" rows={3} required minLength={3} maxLength={500} className="bg-white" />
        </Field>
      </ActionDialog>
    </>
  );
}
