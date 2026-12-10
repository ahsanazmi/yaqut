import Image from "next/image";
import Link from "next/link";
import { cacheLife } from "next/cache";
import { ArrowRight } from "lucide-react";
import { ProductRail } from "@/components/commerce/product-rail";
import { RecentlyViewed } from "@/components/commerce/recently-viewed";
import { serverGet } from "@/lib/api/server";
import type { Category, ProductCard, StoreBrief } from "@/lib/types";

type Artist = StoreBrief & { tagline: string | null; banner_url: string | null; product_count: number };
type Home = {
  featured: ProductCard[];
  best_sellers: ProductCard[];
  new_arrivals: ProductCard[];
  trending: ProductCard[];
  top_rated: ProductCard[];
  categories: Category[];
  featured_artists: Artist[];
};
type Cms = { hero_title?: string; hero_subtitle?: string; banners?: { placement: string; title: string; subtitle: string | null; image_url: string | null; link_url: string | null; cta_label: string | null }[] };

async function getHome() {
  "use cache";
  cacheLife("minutes");
  const [home, cms] = await Promise.all([serverGet<Home>("/home"), serverGet<Cms>("/cms/home")]);
  return { home, cms };
}

const pill =
  "inline-flex items-center gap-2 rounded-full border border-ink/70 px-7 py-2.5 text-sm transition-colors hover:bg-ink hover:text-paper";

function Arch({ src, alt, className, label }: { src?: string | null; alt: string; className?: string; label?: string }) {
  return (
    <div className={`arch relative overflow-hidden bg-gradient-to-b from-[#e9e2d4] to-[#d8cbb2] ${className ?? ""}`}>
      {src ? (
        <Image src={src} alt={alt} fill sizes="(max-width: 768px) 50vw, 25vw" className="object-cover" priority unoptimized />
      ) : (
        <div className="absolute inset-0 flex items-end justify-center pb-10">
          <span className="text-arabic text-5xl text-espresso/40">{label ?? "الله"}</span>
        </div>
      )}
    </div>
  );
}

export default async function HomePage() {
  const { home, cms } = await getHome();
  const featured = home?.featured ?? [];
  const best = home?.best_sellers ?? [];
  const pool = [...featured, ...best, ...(home?.new_arrivals ?? [])].filter((p) => p.image_url);
  const heroA = pool[0];
  const heroB = pool[1];
  const spotlight = featured[0] ?? pool[2] ?? pool[0];
  const categories = (home?.categories ?? []).filter((c) => (c.product_count ?? 0) > 0).slice(0, 8);
  const shownCategories = categories.length >= 4 ? categories : (home?.categories ?? []).slice(0, 8);
  const banner = cms?.banners?.find((b) => b.placement === "home_strip") ?? cms?.banners?.[0];

  return (
    <>
      {/* Hero */}
      <section className="relative overflow-hidden bg-[#efece6]">
        <div aria-hidden className="text-arabic pointer-events-none absolute top-6 right-[8%] text-[14rem] leading-none text-ink/[0.04] select-none md:text-[22rem]">
          بسم الله
        </div>
        <div className="relative mx-auto grid max-w-7xl gap-10 px-4 pt-14 md:grid-cols-[1.1fr_1fr] md:px-8 md:pt-20">
          <div className="flex flex-col pb-12 md:pb-20">
            <h1 className="display text-[3.4rem] leading-[0.95] sm:text-7xl lg:text-[6.5rem]">
              {cms?.hero_title ?? "Islamic wall art"}
            </h1>
            <p className="mt-6 max-w-md text-sm leading-relaxed text-ink/70 md:text-base">
              {cms?.hero_subtitle ??
                "Handmade calligraphy from independent artists: Arabic, Urdu and Quranic art for homes, mosques and gifting."}
            </p>
            <div className="mt-10 md:mt-auto">
              <Link href="/shop" className={pill}>
                Shop now
              </Link>
            </div>
          </div>
          <div className="flex items-end justify-center gap-4 md:justify-end">
            <Arch src={heroA?.image_url} alt={heroA?.title ?? "Calligraphy artwork"} className="h-64 w-40 sm:h-80 sm:w-52 lg:h-[23rem] lg:w-60" label="نور" />
            <Arch src={heroB?.image_url} alt={heroB?.title ?? "Calligraphy in an interior"} className="h-80 w-48 sm:h-[26rem] sm:w-64 lg:h-[30rem] lg:w-72" />
          </div>
        </div>
      </section>

      {/* Mission + best sellers */}
      <section className="bg-paper">
        <div className="mx-auto max-w-7xl px-4 pt-16 md:px-8">
          <blockquote className="max-w-xl text-base leading-relaxed text-ink/75 md:text-lg">
            “Calligraphy is the geometry of the spirit. Every piece here is written, carved or painted by an artist, not a machine,
            and every purchase supports their craft directly.”
          </blockquote>
        </div>
        <ProductRail title="Best sellers" products={best.length ? best : home?.new_arrivals ?? []} />
      </section>

      {/* Spotlight on espresso */}
      {spotlight && (
        <section className="bg-espresso text-paper">
          <div className="mx-auto grid max-w-7xl items-center gap-10 px-4 py-16 md:grid-cols-[auto_1fr] md:px-8 md:py-24">
            <Arch src={spotlight.image_url} alt={spotlight.title} className="mx-auto h-72 w-52 md:h-96 md:w-72" />
            <div className="space-y-6">
              <div className="bg-paper p-8 text-ink md:max-w-lg md:p-10">
                <p className="eyebrow">Featured piece</p>
                <h2 className="display mt-3 text-3xl md:text-4xl">{spotlight.title}</h2>
                {spotlight.store_name && <p className="mt-2 text-sm text-muted-foreground">by {spotlight.store_name}</p>}
                <Link href={`/p/${spotlight.slug}`} className={`${pill} mt-8`}>
                  View piece
                </Link>
              </div>
              <p className="display max-w-xl text-2xl leading-snug text-paper/90 md:text-3xl">
                Pieces that turn a wall into a place of remembrance.
              </p>
            </div>
          </div>
        </section>
      )}

      {/* Categories */}
      <section className="mx-auto max-w-7xl px-4 py-16 md:px-8 md:py-20">
        <div className="mb-10 text-center">
          <p className="eyebrow">Browse</p>
          <h2 className="display mt-2 text-3xl md:text-4xl">Shop by category</h2>
        </div>
        <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
          {shownCategories.map((c, i) => (
            <Link key={c.id} href={`/c/${c.slug}`} className="group relative flex aspect-[4/5] flex-col justify-end overflow-hidden bg-ivory p-5">
              {c.image_url ? (
                <Image src={c.image_url} alt="" fill sizes="25vw" className="object-cover transition duration-700 group-hover:scale-105" unoptimized />
              ) : (
                <span aria-hidden className="text-arabic absolute inset-x-0 top-1/3 text-center text-6xl text-gold/30">
                  {["ب", "ن", "ق", "ص", "ع", "م", "ل", "ه"][i % 8]}
                </span>
              )}
              <div className="relative">
                <p className={`display text-xl ${c.image_url ? "text-paper drop-shadow" : ""}`}>{c.name}</p>
                <p className={`text-xs ${c.image_url ? "text-paper/80" : "text-muted-foreground"}`}>{c.product_count ?? 0} pieces</p>
              </div>
            </Link>
          ))}
        </div>
      </section>

      {/* Custom commission banner (CMS-managed when configured) */}
      <section className="relative overflow-hidden bg-espresso-soft text-paper">
        {banner?.image_url && <Image src={banner.image_url} alt="" fill className="object-cover opacity-40" unoptimized />}
        <div className="relative mx-auto flex max-w-3xl flex-col items-center px-4 py-24 text-center">
          <h2 className="display text-3xl md:text-5xl">{banner?.title ?? "Your words, written by a master’s hand"}</h2>
          <p className="mt-4 max-w-lg text-sm text-paper/80">
            {banner?.subtitle ?? "Commission a name, a dua or a verse in the script of your choice, made to your size and framed for your wall."}
          </p>
          <Link href={banner?.link_url ?? "/c/customized-calligraphy"} className="mt-8 inline-flex items-center gap-2 rounded-full border border-paper/70 px-7 py-2.5 text-sm hover:bg-paper hover:text-ink">
            {banner?.cta_label ?? "Explore custom calligraphy"} <ArrowRight className="size-4" />
          </Link>
        </div>
      </section>

      <ProductRail title="Featured products" products={featured} />
      <div className="bg-ivory/60">
        <ProductRail title="New arrivals" products={home?.new_arrivals ?? []} />
      </div>
      <ProductRail title="Trending now" products={home?.trending ?? []} />

      {/* Artists */}
      {!!home?.featured_artists.length && (
        <section className="mx-auto max-w-7xl px-4 py-16 md:px-8">
          <div className="mb-10 flex items-end justify-between">
            <h2 className="display text-3xl md:text-4xl">Featured artists</h2>
            <Link href="/artists" className="text-sm text-emerald hover:underline">All artists</Link>
          </div>
          <div className="grid grid-cols-2 gap-6 md:grid-cols-4">
            {home.featured_artists.slice(0, 4).map((a) => (
              <Link key={a.id} href={`/artists/${a.slug}`} className="group text-center">
                <div className="arch relative mx-auto aspect-[3/4] w-full overflow-hidden bg-ivory">
                  {(a.banner_url || a.logo_url) && (
                    <Image src={(a.banner_url || a.logo_url)!} alt="" fill sizes="25vw" className="object-cover transition duration-700 group-hover:scale-105" unoptimized />
                  )}
                </div>
                <p className="display mt-4 text-xl">{a.name}</p>
                <p className="text-xs text-muted-foreground">{[a.city, `${a.product_count} pieces`].filter(Boolean).join(" · ")}</p>
              </Link>
            ))}
          </div>
        </section>
      )}

      <RecentlyViewed />

      {/* Sell CTA */}
      <section className="bg-[#efece6]">
        <div className="mx-auto grid max-w-7xl items-center gap-10 px-4 py-16 md:grid-cols-2 md:px-8 md:py-24">
          <div className="space-y-6">
            <h2 className="display text-3xl md:text-5xl">Are you a calligrapher?</h2>
            <p className="max-w-md text-ink/70">
              Open a shop, reach collectors across India, and manage orders, stock and payouts from one place. You can also list your
              pieces on other marketplaces.
            </p>
            <Link href="/sell" className={pill}>Start selling</Link>
          </div>
          <div className="flex items-end justify-center gap-4">
            <Arch src={pool[3]?.image_url} alt="" className="h-56 w-36 md:h-72 md:w-48" label="قلم" />
            <Arch src={pool[4]?.image_url} alt="" className="h-72 w-48 md:h-96 md:w-64" label="حبر" />
          </div>
        </div>
      </section>
    </>
  );
}
