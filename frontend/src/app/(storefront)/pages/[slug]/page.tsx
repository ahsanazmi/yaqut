import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { getPage } from "@/lib/cms";
import { fmtDate } from "@/lib/format";

export async function generateMetadata({ params }: PageProps<"/pages/[slug]">): Promise<Metadata> {
  const { slug } = await params;
  const page = await getPage(slug);
  if (!page) return { title: "Page not found" };
  return { title: page.title, description: page.seo_description ?? undefined, alternates: { canonical: `/pages/${page.slug}` } };
}

async function PageView({ params }: { params: PageProps<"/pages/[slug]">["params"] }) {
  const { slug } = await params;
  const page = await getPage(slug);
  if (!page) notFound();
  return (
    <article className="mx-auto max-w-3xl px-4 py-14 md:px-8 md:py-20">
      <p className="eyebrow">Last updated {fmtDate(page.updated_at)}</p>
      <h1 className="display mt-3 text-5xl md:text-6xl">{page.title}</h1>
      {/* body_html is sanitized by the API with an allow-list before it is stored. */}
      <div className="rich-text mt-10" dangerouslySetInnerHTML={{ __html: page.body_html ?? "" }} />
    </article>
  );
}

export default function CmsPageRoute({ params }: PageProps<"/pages/[slug]">) {
  return (
    <Suspense fallback={<div className="mx-auto h-[60vh] max-w-3xl" />}>
      <PageView params={params} />
    </Suspense>
  );
}
