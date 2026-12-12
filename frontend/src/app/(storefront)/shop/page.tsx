import type { Metadata } from "next";
import { Suspense } from "react";
import { ProductListing } from "@/components/commerce/product-listing";

export const metadata: Metadata = {
  title: "Shop all calligraphy",
  description: "Browse Arabic, Urdu, Islamic and Quranic calligraphy from YAQUT: wall art, wooden and canvas pieces, and personalised gifts.",
};

export default function ShopPage() {
  return (
    <div className="mx-auto max-w-7xl px-4 py-10 md:px-8">
      <header className="mb-10 text-center">
        <p className="eyebrow">The collection</p>
        <h1 className="display mt-2 text-4xl md:text-6xl">All calligraphy</h1>
      </header>
      <Suspense>
        <ProductListing />
      </Suspense>
    </div>
  );
}
