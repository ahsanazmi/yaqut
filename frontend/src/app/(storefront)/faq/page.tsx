import type { Metadata } from "next";
import Link from "next/link";
import { ChevronDown } from "lucide-react";
import { getFaqs } from "@/lib/cms";

export const metadata: Metadata = { title: "Frequently asked questions", alternates: { canonical: "/faq" } };

export default async function FaqPage() {
  const faqs = await getFaqs();
  const groups = Object.entries(faqs.reduce<Record<string, typeof faqs>>((acc, f) => ((acc[f.category] ??= []).push(f), acc), {}));
  const jsonLd = {
    "@context": "https://schema.org",
    "@type": "FAQPage",
    mainEntity: faqs.map((f) => ({ "@type": "Question", name: f.question, acceptedAnswer: { "@type": "Answer", text: f.answer } })),
  };
  return (
    <div className="mx-auto max-w-3xl px-4 py-14 md:px-8 md:py-20">
      <p className="eyebrow">Help</p>
      <h1 className="display mt-3 text-5xl md:text-6xl">Questions, answered</h1>
      {groups.length === 0 ? (
        <p className="mt-10 text-muted-foreground">
          We are writing our FAQ. In the meantime, see <Link href="/pages/shipping-returns" className="text-burgundy underline">shipping & returns</Link>.
        </p>
      ) : (
        <>
          <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(jsonLd).replace(/</g, "\\u003c") }} />
          {groups.map(([cat, items]) => (
            <section key={cat} className="mt-12">
              <h2 className="eyebrow mb-3 text-gold">{cat}</h2>
              <div className="divide-y border-y">
                {items.map((f) => (
                  <details key={f.id} className="group py-4">
                    <summary className="flex cursor-pointer list-none items-center justify-between gap-4 text-lg [&::-webkit-details-marker]:hidden">
                      {f.question}
                      <ChevronDown className="size-4 shrink-0 text-muted-foreground transition-transform group-open:rotate-180" />
                    </summary>
                    <p className="mt-3 text-sm leading-relaxed whitespace-pre-line text-ink/75">{f.answer}</p>
                  </details>
                ))}
              </div>
            </section>
          ))}
        </>
      )}
    </div>
  );
}
