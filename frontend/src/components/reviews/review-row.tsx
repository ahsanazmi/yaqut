import Image from "next/image";
import Link from "next/link";
import { BadgeCheck } from "lucide-react";
import { StatusBadge } from "@/components/dashboard/ui";
import { Stars } from "@/components/reviews/stars";
import { fmtDate } from "@/lib/format";
import type { Review } from "@/lib/social-types";

/** One review as seen from a dashboard (seller or admin), with an action slot. */
export function ReviewRow({ review: r, actions, imageAction, children }: {
  review: Review;
  actions?: React.ReactNode;
  imageAction?: (imageId: string) => React.ReactNode;
  children?: React.ReactNode;
}) {
  return (
    <li className="py-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <Stars value={r.rating} />
            {r.status === "hidden" && <StatusBadge status="hidden" />}
            {!!r.open_reports && <span className="rounded-full bg-destructive/10 px-2 py-0.5 text-xs text-destructive">{r.open_reports} open report{r.open_reports > 1 ? "s" : ""}</span>}
          </div>
          <p className="mt-1 text-xs text-muted-foreground">
            {r.author ?? "Customer"}
            {r.verified_purchase && <span className="ml-1 inline-flex items-center gap-0.5 text-emerald"><BadgeCheck className="size-3" /> Verified</span>}
            {" · "}{fmtDate(r.created_at)}
            {r.product_slug && <> · <Link href={`/p/${r.product_slug}`} className="underline-offset-2 hover:underline">{r.product_title}</Link></>}
            {r.store_name && <> · {r.store_name}</>}
          </p>
        </div>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </div>
      {r.title && <p className="mt-2 font-medium">{r.title}</p>}
      {r.body && <p className="mt-1 text-sm whitespace-pre-line text-ink/80">{r.body}</p>}
      {r.images.length > 0 && (
        <div className="mt-3 flex gap-2">
          {r.images.map((img) => (
            <div key={img.id} className="relative size-16 overflow-hidden rounded border">
              <a href={img.url} target="_blank" rel="noreferrer"><Image src={img.url} alt="Review photo" fill sizes="64px" className="object-cover" unoptimized /></a>
              {imageAction && <div className="absolute top-0.5 right-0.5">{imageAction(img.id)}</div>}
            </div>
          ))}
        </div>
      )}
      {r.status === "hidden" && r.moderation_note && <p className="mt-2 text-xs text-muted-foreground">Moderation note: {r.moderation_note}</p>}
      {r.seller_reply && (
        <div className="mt-3 border-l-2 border-gold pl-3 text-sm">
          <p className="eyebrow">Artist&apos;s reply · {fmtDate(r.seller_replied_at)}</p>
          <p className="mt-1 whitespace-pre-line text-ink/75">{r.seller_reply}</p>
        </div>
      )}
      {children}
    </li>
  );
}
