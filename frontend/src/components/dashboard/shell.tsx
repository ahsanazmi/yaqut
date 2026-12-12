"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { LogOut, Menu, type LucideIcon } from "lucide-react";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { NotificationBell } from "@/components/notifications/bell";
import { useLogout, useMe } from "@/hooks/use-auth";
import { SITE } from "@/lib/site";
import { cn } from "@/lib/utils";

export type NavItem = { href: string; label: string; icon: LucideIcon; exact?: boolean; show?: boolean };

function NavLinks({ items, onNavigate }: { items: NavItem[]; onNavigate?: () => void }) {
  const pathname = usePathname();
  return (
    <nav className="grid gap-0.5">
      {items
        .filter((i) => i.show !== false)
        .map((item) => {
          const active = item.exact ? pathname === item.href : pathname === item.href || pathname.startsWith(item.href + "/");
          const Icon = item.icon;
          return (
            <Link
              key={item.href}
              href={item.href}
              onClick={onNavigate}
              aria-current={active ? "page" : undefined}
              className={cn(
                "flex items-center gap-3 rounded-md px-3 py-2 text-sm transition-colors",
                active ? "bg-burgundy text-paper" : "text-ink/75 hover:bg-sidebar-accent hover:text-ink",
              )}
            >
              <Icon className="size-4" />
              {item.label}
            </Link>
          );
        })}
    </nav>
  );
}

export function DashboardShell({
  title,
  items,
  children,
  footer,
}: {
  title: string;
  items: NavItem[];
  children: React.ReactNode;
  footer?: React.ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const { data: me } = useMe();
  const logout = useLogout();

  const sidebar = (onNavigate?: () => void) => (
    <div className="flex h-full flex-col gap-6 p-4">
      <div className="px-2 pt-2">
        <Link href="/" className="display text-2xl tracking-[0.2em]">
          {SITE.name.toUpperCase()}
        </Link>
        <p className="eyebrow mt-1">{title}</p>
      </div>
      <NavLinks items={items} onNavigate={onNavigate} />
      <div className="mt-auto grid gap-2 border-t pt-4">
        {footer}
        <div className="px-2 text-xs text-muted-foreground">
          <div className="truncate font-medium text-ink">{me?.full_name}</div>
          <div className="truncate">{me?.email}</div>
        </div>
        <button
          onClick={() => logout.mutate()}
          className="flex items-center gap-2 rounded-md px-3 py-2 text-left text-sm text-ink/70 hover:bg-sidebar-accent"
        >
          <LogOut className="size-4" /> Sign out
        </button>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-ivory/60">
      <aside className="sticky top-0 hidden h-screen w-64 shrink-0 border-r bg-sidebar lg:block">{sidebar()}</aside>
      <Sheet open={open} onOpenChange={setOpen}>
        <SheetContent side="left" className="w-72 bg-sidebar p-0">
          <SheetTitle className="sr-only">Navigation</SheetTitle>
          {sidebar(() => setOpen(false))}
        </SheetContent>
      </Sheet>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex h-14 items-center gap-3 border-b bg-paper/90 px-4 backdrop-blur lg:px-8">
          <button className="lg:hidden" onClick={() => setOpen(true)} aria-label="Open navigation">
            <Menu className="size-5" />
          </button>
          <div className="flex-1" />
          <Link href="/" className="text-sm text-muted-foreground hover:text-ink">
            View store
          </Link>
          <NotificationBell />
        </header>
        <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 lg:px-8 lg:py-8">{children}</main>
      </div>
    </div>
  );
}
