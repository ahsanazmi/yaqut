import { cacheLife, cacheTag } from "next/cache";
import { serverGet } from "@/lib/api/server";

export type PublicPage = { id: string; slug: string; title: string; seo_description: string | null; updated_at: string; body_html?: string };
export type PublicFaq = { id: string; category: string; question: string; answer: string };

export async function getPublishedPages() {
  "use cache";
  cacheLife("minutes");
  cacheTag("cms:pages");
  return (await serverGet<PublicPage[]>("/cms/pages")) ?? [];
}

export async function getPage(slug: string) {
  "use cache";
  cacheLife("minutes");
  cacheTag(`cms:page:${slug}`);
  return serverGet<PublicPage>(`/cms/pages/${encodeURIComponent(slug)}`);
}

export async function getFaqs() {
  "use cache";
  cacheLife("minutes");
  cacheTag("cms:faqs");
  return (await serverGet<PublicFaq[]>("/cms/faqs")) ?? [];
}
