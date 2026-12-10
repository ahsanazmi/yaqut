import type { Metadata } from "next";
import Image from "next/image";
import { notFound } from "next/navigation";
import { cacheLife } from "next/cache";
import { Suspense } from "react";
import { MapPin, Star } from "lucide-react";
import { ProductListing } from "@/components/commerce/product-listing";
import { ContactSeller } from "@/components/commerce/contact-seller";
import { serverGet } from "@/lib/api/server";
import type { Store } from "@/lib/types";

async function getStore(slug: string) {
  "use cache";
  cacheLife("minutes");
  return serverGet<Store>(`/stores/${encodeURIComponent(slug)}`);
}

export async function generateMetadata({ params }: PageProps<"/artists/[slug]">): Promise<Metadata> {
  const { slug } = await params;
  const s = await getStore(slug);
  return s ? { title: s.name, description: s.tagline ?? s.description?.slice(0, 160) } : { title: "Artist" };
}

export default function StorePage({ params }: PageProps<"/artists/[slug]">) {
  return (
    <Suspense fallback={<div className="h-[60vh]" />}>
      <StoreView params={params} />
    </Suspense>
  );
}

async function StoreView({ params }: { params: PageProps<"/artists/[slug]">["params"] }) {
  const { slug } = await params;
  const s = await getStore(slug);
  if (!s) notFound();
  return (
    <>
      <section className="relative h-56 bg-espresso md:h-72">
        {s.banner_url && <Image src={s.banner_url} alt="" fill className="object-cover opacity-80" priority unoptimized />}
      </section>
      <div className="mx-auto max-w-7xl px-4 md:px-8">
        <div className="-mt-16 flex flex-col items-center gap-4 text-center md:flex-row md:items-end md:text-left">
          <div className="relative size-32 overflow-hidden rounded-full border-4 border-paper bg-ivory">
            {s.logo_url && <Image src={s.logo_url} alt={`${s.name} logo`} fill className="object-cover" unoptimized />}
          </div>
          <div className="flex-1 pb-2">
            <h1 className="display text-4xl md:text-5xl">{s.name}</h1>
            <p className="mt-1 flex flex-wrap items-center justify-center gap-3 text-sm text-muted-foreground md:justify-start">
              {s.city && <span className="flex items-center gap-1"><MapPin className="size-3.5" /> {s.city}</span>}
              {s.rating_count > 0 && <span className="flex items-center gap-1"><Star className="size-3.5 fill-gold text-gold" /> {s.rating_avg.toFixed(1)} ({s.rating_count})</span>}
            </p>
          </div>
          <ContactSeller storeSlug={s.slug} storeName={s.name} />
        </div>
        {(s.tagline || s.description) && (
          <div className="mx-auto my-10 max-w-3xl text-center">
            {s.tagline && <p className="display text-2xl">{s.tagline}</p>}
            {s.description && <p className="mt-3 whitespace-pre-line text-muted-foreground">{s.description}</p>}
          </div>
        )}
        <div className="py-10">
          <Suspense>
            <ProductListing store={s.slug} />
          </Suspense>
        </div>
        {(s.policies.returns || s.policies.shipping) && (
          <div className="grid gap-8 border-t py-10 md:grid-cols-2">
            {s.policies.shipping && <div><h2 className="eyebrow mb-2">Shipping</h2><p className="whitespace-pre-line text-sm text-muted-foreground">{s.policies.shipping}</p></div>}
            {s.policies.returns && <div><h2 className="eyebrow mb-2">Returns</h2><p className="whitespace-pre-line text-sm text-muted-foreground">{s.policies.returns}</p></div>}
          </div>
        )}
      </div>
    </>
  );
}
