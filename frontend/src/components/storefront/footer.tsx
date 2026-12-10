import Link from "next/link";
import { getPublishedPages } from "@/lib/cms";
import { SITE } from "@/lib/site";

const COLS = [
  { title: "Shop", links: [["All calligraphy", "/shop"], ["Quranic", "/c/quranic-calligraphy"], ["Arabic", "/c/arabic-calligraphy"], ["Urdu", "/c/urdu-calligraphy"], ["Custom orders", "/c/customized-calligraphy"]] },
  { title: "Marketplace", links: [["Our artists", "/artists"], ["Sell with us", "/sell"], ["Seller centre", "/seller"]] },
];

export async function StoreFooter() {
  const pages = await getPublishedPages();
  const cols = [...COLS, { title: "Help", links: [["FAQ", "/faq"], ...pages.map((p) => [p.title, `/pages/${p.slug}`])] }];
  return (
    <footer className="mt-auto bg-espresso text-paper/80">
      <div className="mx-auto grid max-w-7xl gap-10 px-4 py-16 md:grid-cols-[1.4fr_repeat(3,1fr)] md:px-8">
        <div className="space-y-4">
          <p className="display text-3xl tracking-[0.3em] text-paper">{SITE.name.toUpperCase()}</p>
          <p className="max-w-xs text-sm leading-relaxed">
            A marketplace for handmade Islamic, Arabic, Urdu and Quranic calligraphy, made by independent artists across India.
          </p>
          <p className="text-arabic text-2xl text-gold-soft">وَعَلَّمَ بِالْقَلَمِ</p>
        </div>
        {cols.map((c) => (
          <div key={c.title}>
            <p className="eyebrow mb-4 text-paper/50">{c.title}</p>
            <ul className="grid gap-2 text-sm">
              {c.links.map(([label, href]) => (
                <li key={href}>
                  <Link href={href} className="hover:text-paper">{label}</Link>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
      <div className="border-t border-paper/10 py-6 text-center text-xs text-paper/50">
        Secure payments by Razorpay · Prices include applicable taxes
      </div>
    </footer>
  );
}
