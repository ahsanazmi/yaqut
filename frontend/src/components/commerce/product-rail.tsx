"use client";

import { useRef } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { ProductCard } from "@/components/commerce/product-card";
import type { ProductCard as Card } from "@/lib/types";

export function ProductRail({ title, products, dark }: { title: string; products: Card[]; dark?: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  if (!products.length) return null;
  const scroll = (dir: 1 | -1) => ref.current?.scrollBy({ left: dir * ref.current.clientWidth * 0.8, behavior: "smooth" });
  return (
    <section className="py-12 md:py-16">
      <div className="mx-auto max-w-7xl px-4 md:px-8">
        <div className="mb-8 flex items-center justify-between gap-4">
          <span className="w-20" />
          <h2 className={`display text-center text-3xl md:text-4xl ${dark ? "text-paper" : ""}`}>{title}</h2>
          <div className="flex w-20 justify-end gap-2">
            <button onClick={() => scroll(-1)} aria-label="Scroll left" className="rounded-full border border-current/30 p-2 hover:bg-ink/5">
              <ChevronLeft className="size-4" />
            </button>
            <button onClick={() => scroll(1)} aria-label="Scroll right" className="rounded-full border border-current/30 p-2 hover:bg-ink/5">
              <ChevronRight className="size-4" />
            </button>
          </div>
        </div>
        <div ref={ref} className="-mx-4 flex snap-x snap-mandatory gap-5 overflow-x-auto px-4 pb-4 [scrollbar-width:none] md:-mx-8 md:px-8">
          {products.map((p) => (
            <ProductCard key={p.id} product={p} className="w-[46%] shrink-0 snap-start sm:w-[31%] lg:w-[19%]" />
          ))}
        </div>
      </div>
    </section>
  );
}
