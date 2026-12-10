"use client";

import Image from "next/image";
import { useState } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { BadgeCheck, Flag, ThumbsUp } from "lucide-react";
import { ActionDialog } from "@/components/dashboard/action-dialog";
import { NativeSelect, Pagination } from "@/components/dashboard/ui";
import { Field } from "@/components/form";
import { RatingBreakdown, Stars } from "@/components/reviews/stars";
import { Textarea } from "@/components/ui/textarea";
import { useMe } from "@/hooks/use-auth";
import { api } from "@/lib/api/client";
import { fmtDate } from "@/lib/format";
import { REPORT_REASONS, type RatingSummary, type Review } from "@/lib/social-types";
import type { Paged, Product } from "@/lib/types";

type Resp = Paged<Review> & { summary: RatingSummary };

export function ProductReviews({ product }: { product: Product }) {
  const qc = useQueryClient();
  const { data: me } = useMe();
  const [sort, setSort] = useState("recent");
  const [rating, setRating] = useState<number | null>(null);
  const [photos, setPhotos] = useState(false);
  const [page, setPage] = useState(1);
  const key = ["reviews", product.slug, sort, rating, photos, page];
  const q = useQuery({
    queryKey: key,
    queryFn: () => api<Resp>(`/products/${product.slug}/reviews`, { query: { sort, rating: rating ?? undefined, with_photos: photos || undefined, page, page_size: 10 } }),
    placeholderData: keepPreviousData,
  });
  const [voted, setVoted] = useState<Set<string>>(new Set());
  const vote = useMutation({
    mutationFn: (id: string) => api<{ helpful_count: number }>(`/reviews/${id}/helpful`, { method: "POST" }),
    onSuccess: (_, id) => { setVoted((s) => new Set(s).add(id)); qc.invalidateQueries({ queryKey: ["reviews", product.slug] }); },
    onError: (e) => toast.error(e.message),
  });
  const [reporting, setReporting] = useState<Review | null>(null);
  const report = useMutation({
    mutationFn: ({ id, ...body }: { id: string; reason: string; details: string }) => api(`/reviews/${id}/report`, { method: "POST", body }),
    onSuccess: () => { toast.success("Thanks. Our moderators will take a look."); setReporting(null); },
  });
  const s = q.data?.summary;

  return (
    <section id="reviews" className="mx-auto max-w-7xl scroll-mt-24 px-4 py-14 md:px-8" aria-labelledby="reviews-title">
      <h2 id="reviews-title" className="display text-3xl md:text-4xl">Reviews</h2>
      {!s ? <div className="mt-6 h-40 animate-pulse rounded bg-muted/40" /> : s.count === 0 ? (
        <p className="mt-4 text-sm text-muted-foreground">No reviews yet. Buyers can review this piece once it has been delivered.</p>
      ) : (
        <div className="mt-8 grid gap-10 md:grid-cols-[18rem_1fr]">
          <aside className="space-y-4">
            <div>
              <p className="text-5xl font-light tabular-nums">{s.average.toFixed(1)}</p>
              <Stars value={s.average} size="md" className="mt-2" />
              <p className="mt-1 text-sm text-muted-foreground">{s.count} verified review{s.count === 1 ? "" : "s"}</p>
            </div>
            <RatingBreakdown distribution={s.distribution} count={s.count} active={rating} onPick={(r) => { setRating(r); setPage(1); }} />
          </aside>
          <div>
            <div className="mb-4 flex flex-wrap items-center gap-3 text-sm">
              <NativeSelect aria-label="Sort reviews" value={sort} onChange={(e) => { setSort(e.target.value); setPage(1); }} className="h-9 w-44">
                <option value="recent">Most recent</option>
                <option value="helpful">Most helpful</option>
                <option value="highest">Highest rated</option>
                <option value="lowest">Lowest rated</option>
              </NativeSelect>
              <label className="flex items-center gap-2"><input type="checkbox" checked={photos} onChange={(e) => { setPhotos(e.target.checked); setPage(1); }} /> With photos</label>
              {rating && <button type="button" className="text-emerald underline" onClick={() => setRating(null)}>Clear {rating}-star filter</button>}
            </div>
            {!q.data?.items.length ? <p className="text-sm text-muted-foreground">No reviews match.</p> : (
              <ul className="divide-y border-y">
                {q.data.items.map((r) => (
                  <li key={r.id} className="py-6">
                    <div className="flex flex-wrap items-center gap-3">
                      <Stars value={r.rating} />
                      {r.title && <p className="font-medium">{r.title}</p>}
                    </div>
                    <p className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                      {r.author} · {fmtDate(r.created_at)}
                      {r.verified_purchase && <span className="inline-flex items-center gap-1 text-emerald"><BadgeCheck className="size-3.5" /> Verified purchase</span>}
                    </p>
                    {r.body && <p className="mt-3 text-sm leading-relaxed whitespace-pre-line text-ink/80">{r.body}</p>}
                    {r.images.length > 0 && (
                      <div className="mt-3 flex gap-2">
                        {r.images.map((img) => (
                          <a key={img.id} href={img.url} target="_blank" rel="noreferrer" className="relative size-20 overflow-hidden rounded border">
                            <Image src={img.url} alt="Buyer photo" fill sizes="80px" className="object-cover" unoptimized />
                          </a>
                        ))}
                      </div>
                    )}
                    {r.seller_reply && (
                      <div className="mt-4 border-l-2 border-gold pl-4 text-sm">
                        <p className="eyebrow">Reply from the artist</p>
                        <p className="mt-1 whitespace-pre-line text-ink/75">{r.seller_reply}</p>
                      </div>
                    )}
                    <div className="mt-3 flex items-center gap-3 text-xs text-muted-foreground">
                      <button
                        type="button"
                        disabled={!me || voted.has(r.id) || vote.isPending}
                        onClick={() => vote.mutate(r.id)}
                        className="inline-flex items-center gap-1 hover:text-ink disabled:opacity-60"
                        title={me ? undefined : "Sign in to vote"}
                      >
                        <ThumbsUp className="size-3.5" /> Helpful{r.helpful_count ? ` (${r.helpful_count})` : ""}
                      </button>
                      {me && (
                        <button type="button" onClick={() => { report.reset(); setReporting(r); }} className="inline-flex items-center gap-1 hover:text-ink">
                          <Flag className="size-3.5" /> Report
                        </button>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            )}
            {q.data && <Pagination page={page} pageSize={10} total={q.data.total} onPage={setPage} />}
          </div>
        </div>
      )}
      <ActionDialog
        open={!!reporting}
        onOpenChange={(v) => !v && setReporting(null)}
        title="Report this review"
        submitLabel="Send report"
        pending={report.isPending}
        error={report.error}
        onSubmit={(v) => reporting && report.mutate({ id: reporting.id, reason: v.reason, details: v.details })}
      >
        <Field label="What's wrong?" name="reason">
          <NativeSelect id="reason" name="reason" required defaultValue="">
            <option value="" disabled>Choose…</option>
            {Object.entries(REPORT_REASONS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
          </NativeSelect>
        </Field>
        <Field label="Details (optional)" name="details">
          <Textarea id="details" name="details" maxLength={500} className="bg-white" />
        </Field>
      </ActionDialog>
    </section>
  );
}
