"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Flag, MessageSquareReply, Star } from "lucide-react";
import { ActionDialog } from "@/components/dashboard/action-dialog";
import { EmptyState, ErrorState, FilterTabs, LoadingRows, NativeSelect, PageHeader, Pagination, StatCard } from "@/components/dashboard/ui";
import { Field } from "@/components/form";
import { ReviewRow } from "@/components/reviews/review-row";
import { RatingBreakdown, Stars } from "@/components/reviews/stars";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { api } from "@/lib/api/client";
import { REPORT_REASONS, type RatingSummary, type Review } from "@/lib/social-types";
import type { Paged } from "@/lib/types";

type Resp = Paged<Review> & { summary: RatingSummary };

export default function SellerReviewsPage() {
  const qc = useQueryClient();
  const [page, setPage] = useState(1);
  const [rating, setRating] = useState<number | null>(null);
  const [filter, setFilter] = useState<"" | "unreplied">("");
  const [replying, setReplying] = useState<Review | null>(null);
  const [reporting, setReporting] = useState<Review | null>(null);
  const q = useQuery({
    queryKey: ["seller-reviews", page, rating, filter],
    queryFn: () => api<Resp>("/seller/reviews", { query: { page, page_size: 20, rating: rating ?? undefined, unreplied: filter === "unreplied" || undefined } }),
  });
  const refresh = () => qc.invalidateQueries({ queryKey: ["seller-reviews"] });
  const reply = useMutation({
    mutationFn: ({ id, body }: { id: string; body: string }) => api(`/seller/reviews/${id}/reply`, { method: "PUT", body: { body } }),
    onSuccess: () => { refresh(); setReplying(null); toast.success("Reply published"); },
  });
  const removeReply = useMutation({
    mutationFn: (id: string) => api(`/seller/reviews/${id}/reply`, { method: "DELETE" }),
    onSuccess: () => { refresh(); toast.success("Reply removed"); },
    onError: (e) => toast.error(e.message),
  });
  const report = useMutation({
    mutationFn: ({ id, ...body }: { id: string; reason: string; details: string }) => api(`/seller/reviews/${id}/report`, { method: "POST", body }),
    onSuccess: () => { setReporting(null); toast.success("Sent to our moderators. Thank you."); },
  });
  const s = q.data?.summary;

  return (
    <>
      <PageHeader title="Reviews" description="What buyers say about your work. A thoughtful public reply builds trust, especially on critical reviews." />
      {s && (
        <div className="mb-6 grid gap-4 md:grid-cols-[repeat(2,minmax(0,1fr))_minmax(0,1.4fr)]">
          <StatCard label="Store rating" value={<span className="flex items-center gap-2">{s.count ? s.average.toFixed(1) : "—"} {s.count > 0 && <Stars value={s.average} size="md" />}</span>} hint={`${s.count} published review${s.count === 1 ? "" : "s"}`} />
          <StatCard label="Awaiting your reply" value={s.awaiting_reply ?? 0} hint="Published reviews without a reply" />
          <div className="rounded-xl border bg-card p-4">
            <RatingBreakdown distribution={s.distribution} count={s.count} active={rating} onPick={(r) => { setRating(r); setPage(1); }} />
          </div>
        </div>
      )}
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <FilterTabs value={filter} onChange={(v) => { setFilter(v); setPage(1); }} options={[{ value: "", label: "All" }, { value: "unreplied", label: "Needs a reply" }]} />
        {rating && <Button size="sm" variant="ghost" onClick={() => setRating(null)}>Clear {rating}★ filter</Button>}
      </div>
      {q.isLoading ? <LoadingRows /> : q.error ? <ErrorState error={q.error} retry={() => q.refetch()} /> : !q.data?.items.length ? (
        <EmptyState icon={Star} title={filter || rating ? "No reviews match" : "No reviews yet"} description={filter || rating ? undefined : "Reviews appear once buyers receive their orders."} />
      ) : (
        <>
          <ul className="divide-y border-y bg-card px-4">
            {q.data.items.map((r) => (
              <ReviewRow key={r.id} review={r} actions={<>
                {r.status === "published" && (
                  <Button size="sm" variant="outline" onClick={() => { reply.reset(); setReplying(r); }}>
                    <MessageSquareReply /> {r.seller_reply ? "Edit reply" : "Reply"}
                  </Button>
                )}
                {r.seller_reply && <Button size="sm" variant="ghost" disabled={removeReply.isPending} onClick={() => confirm("Remove your public reply?") && removeReply.mutate(r.id)}>Remove reply</Button>}
                <Button size="sm" variant="ghost" aria-label="Report review" onClick={() => { report.reset(); setReporting(r); }}><Flag /></Button>
              </>} />
            ))}
          </ul>
          <Pagination page={page} pageSize={20} total={q.data.total} onPage={setPage} />
        </>
      )}

      <ActionDialog open={!!replying} onOpenChange={(v) => !v && setReplying(null)} title="Public reply" description="Shown under the review on your product page. Be gracious; never ask buyers to contact you off-platform." submitLabel="Publish reply" pending={reply.isPending} error={reply.error}
        onSubmit={(v) => replying && reply.mutate({ id: replying.id, body: v.body })}>
        {replying && <blockquote className="border-l-2 pl-3 text-sm text-muted-foreground"><Stars value={replying.rating} /> {replying.body || replying.title}</blockquote>}
        <Field label="Your reply" name="body">
          <Textarea id="body" name="body" rows={5} required minLength={2} maxLength={1500} defaultValue={replying?.seller_reply ?? ""} className="bg-white" />
        </Field>
      </ActionDialog>

      <ActionDialog open={!!reporting} onOpenChange={(v) => !v && setReporting(null)} title="Report this review" description="Moderators remove reviews that break our guidelines, not ones that are simply negative." submitLabel="Send report" pending={report.isPending} error={report.error}
        onSubmit={(v) => reporting && report.mutate({ id: reporting.id, reason: v.reason, details: v.details })}>
        <Field label="Reason" name="reason">
          <NativeSelect id="reason" name="reason" defaultValue="spam">
            {Object.entries(REPORT_REASONS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
          </NativeSelect>
        </Field>
        <Field label="Details (optional)" name="details">
          <Textarea id="details" name="details" rows={3} maxLength={500} className="bg-white" />
        </Field>
      </ActionDialog>
    </>
  );
}
