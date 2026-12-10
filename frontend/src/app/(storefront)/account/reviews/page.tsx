"use client";

import Image from "next/image";
import Link from "next/link";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ImagePlus, PenLine, Star, Trash2 } from "lucide-react";
import { ActionDialog } from "@/components/dashboard/action-dialog";
import { EmptyState, ErrorState, LoadingRows, StatusBadge } from "@/components/dashboard/ui";
import { Field } from "@/components/form";
import { StarInput, Stars } from "@/components/reviews/stars";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { api } from "@/lib/api/client";
import { fmtDate } from "@/lib/format";
import type { EligibleItem, Review } from "@/lib/social-types";
import type { Paged } from "@/lib/types";

type Target = { kind: "new"; item: EligibleItem } | { kind: "edit"; review: Review };

export default function MyReviewsPage() {
  const qc = useQueryClient();
  const eligible = useQuery({ queryKey: ["my-reviews", "eligible"], queryFn: () => api<EligibleItem[]>("/account/reviews/eligible") });
  const mine = useQuery({ queryKey: ["my-reviews", "list"], queryFn: () => api<Paged<Review>>("/account/reviews", { query: { page_size: 50 } }) });
  const [target, setTarget] = useState<Target | null>(null);
  const [rating, setRating] = useState(5);
  const refresh = () => qc.invalidateQueries({ queryKey: ["my-reviews"] });

  const save = useMutation({
    mutationFn: async ({ body, files }: { body: Record<string, unknown>; files: File[] }) => {
      const r = target?.kind === "edit"
        ? await api<Review>(`/account/reviews/${target.review.id}`, { method: "PUT", body })
        : await api<Review>("/account/reviews", { method: "POST", body: { ...body, order_item_id: target?.kind === "new" ? target.item.order_item_id : undefined } });
      for (const f of files) {
        const fd = new FormData();
        fd.append("file", f);
        await api(`/account/reviews/${r.id}/images`, { method: "POST", body: fd });
      }
    },
    onSuccess: () => { refresh(); toast.success("Thank you! Your review is live."); setTarget(null); },
    onError: () => refresh(),
  });
  const remove = useMutation({
    mutationFn: (id: string) => api(`/account/reviews/${id}`, { method: "DELETE" }),
    onSuccess: () => { refresh(); toast.success("Review deleted"); },
    onError: (e) => toast.error(e.message),
  });
  const removeImage = useMutation({
    mutationFn: ({ review, image }: { review: string; image: string }) => api(`/account/reviews/${review}/images/${image}`, { method: "DELETE" }),
    onSuccess: refresh,
  });
  const open = (t: Target) => { save.reset(); setRating(t.kind === "edit" ? t.review.rating : 5); setTarget(t); };
  const current = target?.kind === "edit" ? target.review : null;
  const photoSlots = 4 - (current?.images.length ?? 0);

  return (
    <div className="grid gap-10">
      <header>
        <h1 className="display text-4xl">My reviews</h1>
        <p className="mt-1 text-sm text-muted-foreground">Your honest words help other buyers and support the artists.</p>
      </header>

      <section>
        <h2 className="eyebrow mb-3">Waiting for your review</h2>
        {eligible.isLoading ? <LoadingRows rows={2} /> : eligible.error ? <ErrorState error={eligible.error} /> : !eligible.data?.length ? (
          <p className="text-sm text-muted-foreground">Nothing to review right now. Delivered pieces appear here.</p>
        ) : (
          <ul className="grid gap-3 sm:grid-cols-2">
            {eligible.data.map((i) => (
              <li key={i.order_item_id} className="flex items-center gap-3 border bg-card p-3">
                <div className="relative aspect-[4/5] w-14 shrink-0 overflow-hidden bg-muted">
                  {i.image_url && <Image src={i.image_url} alt="" fill sizes="56px" className="object-cover" unoptimized />}
                </div>
                <div className="min-w-0 flex-1 text-sm">
                  <p className="truncate font-medium">{i.product_title}</p>
                  <p className="text-xs text-muted-foreground">{i.order_number} · delivered {fmtDate(i.delivered_at)}</p>
                </div>
                <Button size="sm" onClick={() => open({ kind: "new", item: i })}><Star /> Review</Button>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section>
        <h2 className="eyebrow mb-3">Reviews you have written</h2>
        {mine.isLoading ? <LoadingRows rows={2} /> : mine.error ? <ErrorState error={mine.error} /> : !mine.data?.items.length ? (
          <EmptyState icon={PenLine} title="No reviews yet" />
        ) : (
          <ul className="divide-y border-y">
            {mine.data.items.map((r) => (
              <li key={r.id} className="py-5">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <Link href={`/p/${r.product_slug}#reviews`} className="font-medium hover:text-emerald">{r.product_title}</Link>
                    <div className="mt-1 flex items-center gap-2"><Stars value={r.rating} /><span className="text-xs text-muted-foreground">{fmtDate(r.created_at)}</span></div>
                  </div>
                  <div className="flex items-center gap-2">
                    {r.status === "hidden" && <StatusBadge status="hidden" />}
                    <Button size="sm" variant="outline" onClick={() => open({ kind: "edit", review: r })}>Edit</Button>
                    <Button size="sm" variant="ghost" aria-label="Delete review" disabled={remove.isPending} onClick={() => confirm("Delete this review?") && remove.mutate(r.id)}><Trash2 /></Button>
                  </div>
                </div>
                {r.status === "hidden" && r.moderation_note && <p className="mt-2 text-xs text-destructive">Hidden by moderators: {r.moderation_note}</p>}
                {r.title && <p className="mt-2 font-medium">{r.title}</p>}
                {r.body && <p className="mt-1 text-sm whitespace-pre-line text-ink/80">{r.body}</p>}
                {r.images.length > 0 && (
                  <div className="mt-3 flex gap-2">
                    {r.images.map((img) => (
                      <div key={img.id} className="group relative size-16 overflow-hidden rounded border">
                        <Image src={img.url} alt="Your photo" fill sizes="64px" className="object-cover" unoptimized />
                        <button type="button" aria-label="Remove photo" onClick={() => removeImage.mutate({ review: r.id, image: img.id })} className="absolute inset-0 hidden items-center justify-center bg-black/50 text-paper group-hover:flex">
                          <Trash2 className="size-4" />
                        </button>
                      </div>
                    ))}
                  </div>
                )}
                {r.seller_reply && <div className="mt-3 border-l-2 border-gold pl-3 text-sm"><p className="eyebrow">Artist&apos;s reply</p><p className="mt-1 text-ink/75">{r.seller_reply}</p></div>}
              </li>
            ))}
          </ul>
        )}
      </section>

      <ActionDialog
        open={!!target}
        onOpenChange={(v) => !v && setTarget(null)}
        title={target?.kind === "new" ? `Review ${target.item.product_title}` : `Edit your review`}
        submitLabel={target?.kind === "new" ? "Publish review" : "Save changes"}
        wide
        pending={save.isPending}
        error={save.error}
        onSubmit={(v, el) => {
          const files = Array.from((el.elements.namedItem("photos") as HTMLInputElement | null)?.files ?? []).slice(0, photoSlots);
          save.mutate({ body: { rating, title: v.title || null, body: v.body }, files });
        }}
      >
        <StarInput value={rating} onChange={setRating} />
        <Field label="Headline (optional)" name="title">
          <Input id="title" name="title" maxLength={120} defaultValue={current?.title ?? ""} className="h-10 bg-white" />
        </Field>
        <Field label="Your review" name="body" hint="What did you love? How is the finish, the packing, the script?">
          <Textarea id="body" name="body" rows={5} maxLength={3000} defaultValue={current?.body ?? ""} className="bg-white" />
        </Field>
        {photoSlots > 0 && (
          <Field label={`Photos (up to ${photoSlots})`} name="photos" hint="JPEG, PNG or WebP. Location data is removed.">
            <label className="flex cursor-pointer items-center gap-2 rounded-lg border border-dashed bg-paper p-3 text-sm text-muted-foreground">
              <ImagePlus className="size-4" />
              <input id="photos" name="photos" type="file" accept="image/jpeg,image/png,image/webp" multiple className="text-sm" />
            </label>
          </Field>
        )}
      </ActionDialog>
    </div>
  );
}
