import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { cacheLife, cacheTag } from "next/cache";
import { Suspense } from "react";
import { Star } from "lucide-react";
import { BuyBox } from "@/components/commerce/buy-box";
import { MessageSellerButton } from "@/components/messaging/message-seller";
import { Gallery } from "@/components/commerce/gallery";
import { ProductExtras } from "@/components/commerce/product-extras";
import { serverGet } from "@/lib/api/server";
import { SITE } from "@/lib/site";
import { titleCase } from "@/lib/format";
import type { Product } from "@/lib/types";

async function getProduct(slug: string) {
  "use cache";
  cacheLife("minutes");
  cacheTag(`product:${slug}`);
  return serverGet<Product>(`/products/${encodeURIComponent(slug)}`);
}

export async function generateMetadata({ params }: PageProps<"/p/[slug]">): Promise<Metadata> {
  const { slug } = await params;
  const p = await getProduct(slug);
  if (!p) return { title: "Product not found" };
  const description = p.description.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim().slice(0, 160);
  return {
    title: p.title,
    description,
    alternates: { canonical: `/p/${p.slug}` },
    openGraph: { title: p.title, description, images: p.images.slice(0, 1).map((i) => ({ url: i.url })) },
  };
}

export default function ProductPage({ params }: PageProps<"/p/[slug]">) {
  return (
    <Suspense fallback={<div className="mx-auto h-[70vh] max-w-7xl" />}>
      <ProductView params={params} />
    </Suspense>
  );
}

async function ProductView({ params }: { params: PageProps<"/p/[slug]">["params"] }) {
  const { slug } = await params;
  const p = await getProduct(slug);
  if (!p) notFound();

  const prices = p.variants.map((v) => v.price_paise);
  const jsonLd = {
    "@context": "https://schema.org",
    "@type": "Product",
    name: p.title,
    image: p.images.map((i) => i.url),
    description: p.description.replace(/<[^>]+>/g, " ").trim().slice(0, 500),
    sku: p.variants[0]?.sku,
    brand: p.store ? { "@type": "Brand", name: p.store.name } : undefined,
    aggregateRating: p.rating_count ? { "@type": "AggregateRating", ratingValue: p.rating_avg, reviewCount: p.rating_count } : undefined,
    offers: {
      "@type": "AggregateOffer",
      priceCurrency: "INR",
      lowPrice: Math.min(...prices) / 100,
      highPrice: Math.max(...prices) / 100,
      availability: p.variants.some((v) => v.available === null || (v.available ?? 0) > 0)
        ? "https://schema.org/InStock"
        : "https://schema.org/OutOfStock",
      url: `${SITE.url}/p/${p.slug}`,
    },
  };

  return (
    <>
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(jsonLd).replace(/</g, "\\u003c") }} />
      <div className="mx-auto max-w-7xl px-4 py-8 md:px-8 md:py-12">
        <nav aria-label="Breadcrumb" className="mb-6 text-xs text-muted-foreground">
          <Link href="/" className="hover:text-ink">Home</Link> / <Link href={`/c/${p.category.slug}`} className="hover:text-ink">{p.category.name}</Link> / <span className="text-ink">{p.title}</span>
        </nav>
        <div className="grid gap-10 lg:grid-cols-[1.15fr_1fr] lg:gap-16">
          <Gallery images={p.images} title={p.title} />
          <div className="space-y-6">
            <div className="space-y-3">
              {p.store && (
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <Link href={`/artists/${p.store.slug}`} className="eyebrow hover:text-ink">{p.store.name}</Link>
                  <MessageSellerButton productId={p.id} storeName={p.store.name} variant="link" className="h-auto px-0 text-xs" />
                </div>
              )}
              <h1 className="display text-4xl leading-tight md:text-5xl">{p.title}</h1>
              {p.subtitle && <p className="text-arabic text-3xl text-emerald">{p.subtitle}</p>}
              {p.rating_count > 0 && (
                <a href="#reviews" className="flex items-center gap-1 text-sm text-muted-foreground">
                  <Star className="size-4 fill-gold text-gold" /> {p.rating_avg.toFixed(1)} · {p.rating_count} review{p.rating_count === 1 ? "" : "s"}
                </a>
              )}
            </div>
            <BuyBox product={p} />
            <dl className="grid grid-cols-2 gap-x-6 gap-y-3 border-t pt-6 text-sm">
              {[
                ["Script", p.script_style && titleCase(p.script_style)],
                ["Language", p.language && titleCase(p.language)],
                ["Materials", p.materials],
                ["Dispatch", p.product_type === "digital" ? "Instant download" : `Ships in ${p.lead_time_days} day${p.lead_time_days === 1 ? "" : "s"}`],
                ["Returns", p.is_returnable ? "7-day returns" : "Non-returnable"],
              ]
                .filter(([, v]) => v)
                .map(([k, v]) => (
                  <div key={k}>
                    <dt className="text-xs text-muted-foreground">{k}</dt>
                    <dd>{v}</dd>
                  </div>
                ))}
            </dl>
            <div className="border-t pt-6">
              <h2 className="eyebrow mb-3">About this piece</h2>
              <div className="prose prose-sm max-w-none text-ink/80 [&_li]:ml-4 [&_ol]:list-decimal [&_p]:mb-3 [&_ul]:list-disc" dangerouslySetInnerHTML={{ __html: p.description }} />
            </div>
          </div>
        </div>
      </div>
      <ProductExtras product={p} />
    </>
  );
}
