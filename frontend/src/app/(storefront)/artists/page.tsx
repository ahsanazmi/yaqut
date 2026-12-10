import type { Metadata } from "next";
import Image from "next/image";
import Link from "next/link";
import { cacheLife } from "next/cache";
import { EmptyState } from "@/components/dashboard/ui";
import { serverGet } from "@/lib/api/server";
import type { StoreBrief } from "@/lib/types";

type Artist = StoreBrief & { tagline: string | null; banner_url: string | null; product_count: number };

export const metadata: Metadata = { title: "Artists", description: "Meet the calligraphers selling on our marketplace." };

async function getArtists() {
  "use cache";
  cacheLife("minutes");
  return (await serverGet<Artist[]>("/artists?limit=100")) ?? [];
}

export default async function ArtistsPage() {
  const artists = await getArtists();
  return (
    <div className="mx-auto max-w-7xl px-4 py-12 md:px-8">
      <header className="mb-12 text-center">
        <p className="eyebrow">The makers</p>
        <h1 className="display mt-2 text-4xl md:text-6xl">Our artists</h1>
      </header>
      {!artists.length ? (
        <EmptyState title="Artists are setting up their shops" description="Check back soon." />
      ) : (
        <div className="grid grid-cols-2 gap-x-6 gap-y-12 md:grid-cols-4">
          {artists.map((a) => (
            <Link key={a.id} href={`/artists/${a.slug}`} className="group text-center">
              <div className="arch relative aspect-[3/4] overflow-hidden bg-ivory">
                {(a.banner_url || a.logo_url) && <Image src={(a.banner_url || a.logo_url)!} alt="" fill sizes="25vw" className="object-cover transition duration-700 group-hover:scale-105" unoptimized />}
              </div>
              <p className="display mt-4 text-xl">{a.name}</p>
              {a.tagline && <p className="line-clamp-1 text-xs text-muted-foreground">{a.tagline}</p>}
              <p className="text-xs text-muted-foreground">{[a.city, `${a.product_count} pieces`].filter(Boolean).join(" · ")}</p>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
