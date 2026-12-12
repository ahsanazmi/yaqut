import type { Metadata } from "next";
import { Suspense } from "react";
import { NewsletterAction } from "@/components/storefront/newsletter-action";

export const metadata: Metadata = { title: "Confirm subscription", robots: { index: false } };

export default function Page() {
  return (
    <Suspense>
      <NewsletterAction kind="confirm" />
    </Suspense>
  );
}
