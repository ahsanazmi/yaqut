"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect } from "react";
import {
  BadgePercent,
  Boxes,
  FileClock,
  FolderTree,
  LayoutDashboard,
  LayoutTemplate,
  Landmark,
  MessageSquare,
  Receipt,
  Settings,
  ShieldCheck,
  Star,
  Undo2,
  Warehouse,
  Users,
  Mail,
} from "lucide-react";
import { DashboardShell, type NavItem } from "@/components/dashboard/shell";
import { Spinner } from "@/components/dashboard/ui";
import { hasPermission, useMe } from "@/hooks/use-auth";

export function AdminGate({ children }: { children: React.ReactNode }) {
  const { data: me, isLoading } = useMe();
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    if (isLoading) return;
    if (me === null) router.replace(`/login?next=${encodeURIComponent(pathname)}`);
    else if (me && !me.is_staff) router.replace("/");
  }, [me, isLoading, router, pathname]);

  if (isLoading || !me?.is_staff) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <Spinner className="size-6" />
      </div>
    );
  }
  const can = (p: string) => hasPermission(me, p);
  const nav: NavItem[] = [
    { href: "/admin", label: "Dashboard", icon: LayoutDashboard, exact: true, show: can("finance:read") || can("orders:read") },
    { href: "/admin/orders", label: "Orders", icon: Receipt, show: can("orders:read") },
    { href: "/admin/returns", label: "Returns", icon: Undo2, show: can("orders:read") },
    { href: "/admin/products", label: "Products", icon: Boxes, show: can("products:manage") },
    { href: "/admin/inventory", label: "Inventory", icon: Warehouse, show: can("inventory:manage") },
    { href: "/admin/categories", label: "Categories", icon: FolderTree, show: can("categories:manage") },
    { href: "/admin/customers", label: "Customers", icon: Users, show: can("users:read") },
    { href: "/admin/reviews", label: "Reviews & reports", icon: Star, show: can("reviews:moderate") },
    { href: "/admin/messages", label: "Messages", icon: MessageSquare, show: can("orders:read") },
    { href: "/admin/finance", label: "Finance & reports", icon: Landmark, show: can("finance:read") },
    { href: "/admin/coupons", label: "Coupons", icon: BadgePercent, show: can("coupons:manage") },
    { href: "/admin/content", label: "Website content", icon: LayoutTemplate, show: can("cms:manage") },
    { href: "/admin/newsletter", label: "Newsletter", icon: Mail, show: can("cms:manage") },
    { href: "/admin/staff", label: "Staff & roles", icon: ShieldCheck, show: can("users:manage") },
    { href: "/admin/settings", label: "Settings", icon: Settings, show: can("settings:manage") },
    { href: "/admin/audit", label: "Audit log", icon: FileClock, show: can("audit:read") },
  ];
  return (
    <DashboardShell title="Admin" items={nav}>
      {children}
    </DashboardShell>
  );
}
