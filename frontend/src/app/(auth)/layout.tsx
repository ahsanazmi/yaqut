import Link from "next/link";
import { SITE } from "@/lib/site";

export default function AuthLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="grid min-h-screen lg:grid-cols-[1fr_1.1fr]">
      <aside className="relative hidden overflow-hidden bg-espresso text-paper lg:flex lg:flex-col lg:justify-between lg:p-12">
        <Link href="/" className="display text-3xl tracking-[0.2em]">
          {SITE.name.toUpperCase()}
        </Link>
        <div className="mx-auto flex flex-col items-center gap-8">
          <div className="arch flex h-80 w-60 items-end justify-center border border-gold/40 bg-gradient-to-b from-espresso-soft to-espresso pb-14">
            <span className="text-arabic text-6xl text-gold-soft">قلم</span>
          </div>
          <p className="display max-w-sm text-center text-3xl leading-snug">
            Where every letter is a work of devotion.
          </p>
        </div>
        <p className="eyebrow text-paper/50">{SITE.tagline}</p>
      </aside>
      <main className="flex items-center justify-center bg-paper px-6 py-12">
        <div className="w-full max-w-md">
          <Link href="/" className="display mb-10 block text-center text-3xl tracking-[0.2em] lg:hidden">
            {SITE.name.toUpperCase()}
          </Link>
          {children}
        </div>
      </main>
    </div>
  );
}
