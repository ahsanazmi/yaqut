"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "@/lib/utils";

const ITEMS = [
  ["/account", "Overview"],
  ["/account/orders", "Orders"],
  ["/account/returns", "Returns"],
  ["/wishlist", "Wishlist"],
  ["/account/addresses", "Addresses"],
  ["/account/reviews", "My reviews"],
  ["/account/messages", "Messages"],
  ["/account/notifications", "Notifications"],
  ["/account/profile", "Profile & security"],
];

export function AccountNav() {
  const pathname = usePathname();
  return (
    <nav aria-label="Account" className="flex gap-1 overflow-x-auto md:flex-col">
      {ITEMS.map(([href, label]) => {
        const active = href === "/account" ? pathname === href : pathname.startsWith(href);
        return (
          <Link key={href} href={href} aria-current={active ? "page" : undefined}
            className={cn("rounded-md px-3 py-2 text-sm whitespace-nowrap", active ? "bg-ink text-paper" : "text-ink/70 hover:bg-muted")}>
            {label}
          </Link>
        );
      })}
    </nav>
  );
}
