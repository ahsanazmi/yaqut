import { StoreFooter } from "@/components/storefront/footer";
import { StoreHeader } from "@/components/storefront/header";

export default function StorefrontLayout({ children }: { children: React.ReactNode }) {
  return (
    <>
      <StoreHeader announcement="Free shipping on orders above ₹2,499 · Handmade by independent artists" />
      <main className="flex-1">{children}</main>
      <StoreFooter />
    </>
  );
}
