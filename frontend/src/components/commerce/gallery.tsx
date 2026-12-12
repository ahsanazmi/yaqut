"use client";

import Image from "next/image";
import { useState } from "react";
import type { ProductImage } from "@/lib/types";
import { cn } from "@/lib/utils";

export function Gallery({ images, title }: { images: ProductImage[]; title: string }) {
  const [active, setActive] = useState(0);
  const img = images[active];
  return (
    <div className="grid gap-3 md:grid-cols-[72px_1fr]">
      <div className="order-2 flex gap-2 overflow-x-auto md:order-1 md:flex-col">
        {images.map((im, i) => (
          <button
            key={im.id}
            onClick={() => setActive(i)}
            aria-label={`Show image ${i + 1}`}
            aria-current={i === active}
            className={cn("relative aspect-[4/5] w-16 shrink-0 overflow-hidden border-2 md:w-full", i === active ? "border-burgundy" : "border-transparent opacity-70 hover:opacity-100")}
          >
            <Image src={im.url} alt="" fill sizes="72px" className="object-cover" unoptimized />
          </button>
        ))}
      </div>
      <div className="relative order-1 aspect-[4/5] overflow-hidden bg-muted md:order-2">
        {img ? (
          <Image src={img.url} alt={img.alt_text ?? title} fill sizes="(max-width: 1024px) 100vw, 55vw" className="object-cover" priority unoptimized />
        ) : (
          <div className="text-arabic flex h-full items-center justify-center text-7xl text-gold/40">قلم</div>
        )}
      </div>
    </div>
  );
}
