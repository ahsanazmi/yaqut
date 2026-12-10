import { Suspense } from "react";
import { AccountNav } from "@/components/storefront/account-nav";

export default function AccountLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="mx-auto grid max-w-6xl gap-8 px-4 py-10 md:grid-cols-[200px_1fr] md:px-8">
      <Suspense>
        <AccountNav />
      </Suspense>
      <div className="min-w-0">{children}</div>
    </div>
  );
}
