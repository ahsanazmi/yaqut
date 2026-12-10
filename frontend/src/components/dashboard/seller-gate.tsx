"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";
import {
  BarChart3,
  Boxes,
  Globe2,
  LayoutDashboard,
  MessageSquare,
  Package,
  Receipt,
  RotateCcw,
  Star,
  Store,
  Wallet,
} from "lucide-react";
import { DashboardShell, type NavItem } from "@/components/dashboard/shell";
import { Spinner } from "@/components/dashboard/ui";
import { useMe } from "@/hooks/use-auth";

const NAV: NavItem[] = [
  { href: "/seller", label: "Dashboard", icon: LayoutDashboard, exact: true },
  { href: "/seller/orders", label: "Orders", icon: Receipt },
  { href: "/seller/returns", label: "Returns", icon: RotateCcw },
  { href: "/seller/products", label: "Products", icon: Package },
  { href: "/seller/inventory", label: "Inventory", icon: Boxes },
  { href: "/seller/finance", label: "Earnings & payouts", icon: Wallet },
  { href: "/seller/reports", label: "Reports", icon: BarChart3 },
  { href: "/seller/reviews", label: "Reviews", icon: Star },
  { href: "/seller/messages", label: "Messages", icon: MessageSquare },
  { href: "/seller/marketplaces", label: "Marketplaces", icon: Globe2 },
  { href: "/seller/store", label: "Store settings", icon: Store },
];

export function SellerGate({ children }: { children: React.ReactNode }) {
  const { data: me, isLoading } = useMe();
  const pathname = usePathname();
  const router = useRouter();
  const onboarding = pathname.startsWith("/seller/onboarding");
  const approved = me?.seller_status === "approved";

  useEffect(() => {
    if (isLoading) return;
    if (me === null) router.replace(`/login?next=${encodeURIComponent(pathname)}`);
    else if (me && !approved && !onboarding) router.replace("/seller/onboarding");
  }, [me, isLoading, approved, onboarding, pathname, router]);

  if (isLoading || !me || (!approved && !onboarding)) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <Spinner className="size-6" />
      </div>
    );
  }
  if (onboarding && !approved) {
    return <div className="min-h-screen bg-ivory/60">{children}</div>;
  }
  return (
    <DashboardShell title="Seller centre" items={NAV}>
      {children}
    </DashboardShell>
  );
}
