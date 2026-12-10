import type { Metadata } from "next";
import Link from "next/link";
import { BadgeCheck, Globe2, PackageCheck, Wallet } from "lucide-react";

export const metadata: Metadata = { title: "Sell your calligraphy", description: "Open a shop and reach collectors across India." };

const STEPS = [
  { icon: BadgeCheck, title: "Apply & verify", body: "Tell us about your work and upload PAN and ID. Our team reviews applications within a few working days." },
  { icon: PackageCheck, title: "List your pieces", body: "Photos, sizes, frames, personalisation and stock. You stay in control of pricing and inventory." },
  { icon: Wallet, title: "Get paid", body: "Customers pay securely online. Earnings, minus commission, are paid to your bank after delivery." },
  { icon: Globe2, title: "Grow beyond one store", body: "Manage listings for other marketplaces from one catalog as integrations are approved." },
];

export default function SellPage() {
  return (
    <>
      <section className="bg-[#efece6]">
        <div className="mx-auto max-w-4xl px-4 py-20 text-center md:py-28">
          <p className="eyebrow">For calligraphers & artisans</p>
          <h1 className="display mt-4 text-5xl md:text-7xl">Share your craft with the world</h1>
          <p className="mx-auto mt-6 max-w-xl text-ink/70">One dashboard for orders, stock, earnings and your public shop. No listing fees: a commission only when you sell.</p>
          <Link href="/seller/onboarding" className="mt-10 inline-flex rounded-full bg-emerald px-8 py-3 text-paper hover:bg-emerald-soft">Open your shop</Link>
        </div>
      </section>
      <section className="mx-auto grid max-w-6xl gap-10 px-4 py-20 md:grid-cols-4 md:px-8">
        {STEPS.map((s, i) => (
          <div key={s.title} className="space-y-3">
            <s.icon className="size-7 text-gold" />
            <p className="eyebrow">Step {i + 1}</p>
            <h2 className="display text-2xl">{s.title}</h2>
            <p className="text-sm text-muted-foreground">{s.body}</p>
          </div>
        ))}
      </section>
    </>
  );
}
