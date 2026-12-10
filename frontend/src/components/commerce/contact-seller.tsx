"use client";

import Link from "next/link";
import { MessageSquare } from "lucide-react";
import { useMe } from "@/hooks/use-auth";

/** Opens platform messaging with the seller (contact details are never exposed). */
export function ContactSeller({ storeSlug, storeName }: { storeSlug: string; storeName: string }) {
  const { data: me } = useMe();
  const href = me ? `/account/messages?store=${encodeURIComponent(storeSlug)}` : `/login?next=${encodeURIComponent(`/artists/${storeSlug}`)}`;
  return (
    <Link href={href} className="inline-flex items-center gap-2 rounded-full border border-ink/60 px-5 py-2 text-sm hover:bg-ink hover:text-paper">
      <MessageSquare className="size-4" /> Message {storeName}
    </Link>
  );
}
