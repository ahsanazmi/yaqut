import type { Metadata } from "next";
import { Suspense } from "react";
import { NewsletterAction } from "@/components/storefront/newsletter-action";

export const metadata: Metadata = { title: "Unsubscribe", robots: { index: false } };

export default function Page() {
  return (
    <Suspense>
      <NewsletterAction kind="unsubscribe" />
    </Suspense>
  );
}
