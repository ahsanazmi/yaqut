"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { Heart } from "lucide-react";
import { ProductCard } from "@/components/commerce/product-card";
import { EmptyState, Spinner } from "@/components/dashboard/ui";
import { buttonVariants } from "@/components/ui/button";
import { useMe } from "@/hooks/use-auth";
import { api } from "@/lib/api/client";
import type { ProductCard as Card } from "@/lib/types";

export default function WishlistPage() {
  const { data: me, isLoading: meLoading } = useMe();
  const q = useQuery({ queryKey: ["wishlist", "items"], queryFn: () => api<Card[]>("/wishlist"), enabled: !!me });
  return (
    <div className="mx-auto max-w-7xl px-4 py-10 md:px-8">
      <h1 className="display mb-8 text-4xl md:text-5xl">Wishlist</h1>
      {meLoading || q.isLoading ? (
        <Spinner />
      ) : !me ? (
        <EmptyState icon={Heart} title="Sign in to see your wishlist" action={<Link href="/login?next=/wishlist" className={buttonVariants({ className: "rounded-full" })}>Sign in</Link>} />
      ) : !q.data?.length ? (
        <EmptyState icon={Heart} title="Nothing saved yet" description="Tap the heart on any piece to save it for later." action={<Link href="/shop" className={buttonVariants({ className: "rounded-full" })}>Browse</Link>} />
      ) : (
        <div className="grid grid-cols-2 gap-x-5 gap-y-10 md:grid-cols-3 lg:grid-cols-4">
          {q.data.map((p) => <ProductCard key={p.id} product={p} />)}
        </div>
      )}
    </div>
  );
}
