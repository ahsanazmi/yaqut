import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { cacheLife } from "next/cache";
import { Suspense } from "react";
import { ProductListing } from "@/components/commerce/product-listing";
import { serverGet } from "@/lib/api/server";
import type { Category } from "@/lib/types";

async function getCategories() {
  "use cache";
  cacheLife("hours");
  return (await serverGet<Category[]>("/categories")) ?? [];
}

export async function generateStaticParams() {
  const cats = await getCategories();
  return cats.length ? cats.map((c) => ({ slug: c.slug })) : [{ slug: "arabic-calligraphy" }];
}

export async function generateMetadata({ params }: PageProps<"/c/[slug]">): Promise<Metadata> {
  const { slug } = await params;
  const cat = (await getCategories()).find((c) => c.slug === slug);
  if (!cat) return { title: "Category" };
  return { title: cat.name, description: cat.description ?? undefined, alternates: { canonical: `/c/${slug}` } };
}

export default async function CategoryPage({ params }: PageProps<"/c/[slug]">) {
  const { slug } = await params;
  const cat = (await getCategories()).find((c) => c.slug === slug);
  if (!cat) notFound();
  return (
    <div className="mx-auto max-w-7xl px-4 py-10 md:px-8">
      <header className="mx-auto mb-10 max-w-2xl text-center">
        <p className="eyebrow">Category</p>
        <h1 className="display mt-2 text-4xl md:text-6xl">{cat.name}</h1>
        {cat.description && <p className="mt-4 text-muted-foreground">{cat.description}</p>}
      </header>
      <Suspense>
        <ProductListing category={slug} />
      </Suspense>
    </div>
  );
}
