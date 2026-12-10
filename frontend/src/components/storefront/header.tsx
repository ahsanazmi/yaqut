"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Heart, Menu, Search, ShoppingBag, User, X } from "lucide-react";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { useCart } from "@/hooks/use-cart";
import { useLogout, useMe } from "@/hooks/use-auth";
import { SITE } from "@/lib/site";

const NAV = [
  { href: "/shop", label: "Shop" },
  { href: "/c/islamic-wall-art", label: "Wall art" },
  { href: "/c/customized-calligraphy", label: "Custom" },
  { href: "/artists", label: "Artists" },
  { href: "/faq", label: "FAQ" },
];

export function StoreHeader({ announcement }: { announcement?: string }) {
  const { data: me } = useMe();
  const { data: cart } = useCart();
  const logout = useLogout();
  const router = useRouter();
  const [menu, setMenu] = useState(false);
  const [search, setSearch] = useState(false);
  const [q, setQ] = useState("");

  return (
    <header className="sticky top-0 z-30 bg-paper/95 backdrop-blur supports-[backdrop-filter]:bg-paper/80">
      {announcement && (
        <div className="bg-ink py-2 text-center text-[11px] tracking-[0.2em] text-paper uppercase">{announcement}</div>
      )}
      <div className="mx-auto grid h-16 max-w-7xl grid-cols-[1fr_auto_1fr] items-center px-4 md:h-20 md:px-8">
        <div className="flex items-center gap-6">
          <button className="md:hidden" aria-label="Open menu" onClick={() => setMenu(true)}>
            <Menu className="size-5" />
          </button>
          <nav className="hidden gap-6 text-[13px] text-ink/80 md:flex" aria-label="Main">
            {NAV.slice(0, 4).map((n) => (
              <Link key={n.href} href={n.href} className="hover:text-ink">
                {n.label}
              </Link>
            ))}
          </nav>
        </div>
        <Link href="/" className="display text-2xl tracking-[0.3em] md:text-3xl" aria-label={`${SITE.name} home`}>
          {SITE.name.toUpperCase()}
        </Link>
        <div className="flex items-center justify-end gap-1 md:gap-2">
          <button className="rounded-full p-2 hover:bg-muted" aria-label="Search" onClick={() => setSearch((s) => !s)}>
            {search ? <X className="size-5" /> : <Search className="size-5" />}
          </button>
          <Link href="/wishlist" className="hidden rounded-full p-2 hover:bg-muted sm:block" aria-label="Wishlist">
            <Heart className="size-5" />
          </Link>
          {me ? (
            <DropdownMenu>
              <DropdownMenuTrigger className="rounded-full p-2 hover:bg-muted" aria-label="Account menu">
                <User className="size-5" />
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-52">
                <div className="px-2 py-1.5 text-xs text-muted-foreground">{me.full_name}</div>
                <DropdownMenuSeparator />
                <DropdownMenuItem onClick={() => router.push("/account")}>My account</DropdownMenuItem>
                <DropdownMenuItem onClick={() => router.push("/account/orders")}>Orders</DropdownMenuItem>
                <DropdownMenuItem onClick={() => router.push("/wishlist")}>Wishlist</DropdownMenuItem>
                {me.seller_status && (
                  <DropdownMenuItem onClick={() => router.push(me.seller_status === "approved" ? "/seller" : "/seller/onboarding")}>
                    Seller centre
                  </DropdownMenuItem>
                )}
                {me.is_staff && <DropdownMenuItem onClick={() => router.push("/admin")}>Admin</DropdownMenuItem>}
                <DropdownMenuSeparator />
                <DropdownMenuItem onClick={() => logout.mutate()}>Sign out</DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          ) : (
            <Link href="/login" className="rounded-full p-2 hover:bg-muted" aria-label="Sign in">
              <User className="size-5" />
            </Link>
          )}
          <Link href="/cart" className="relative rounded-full p-2 hover:bg-muted" aria-label={`Cart, ${cart?.item_count ?? 0} items`}>
            <ShoppingBag className="size-5" />
            {!!cart?.item_count && (
              <span className="absolute top-0.5 right-0.5 flex size-4 items-center justify-center rounded-full bg-emerald text-[10px] text-paper">
                {cart.item_count}
              </span>
            )}
          </Link>
        </div>
      </div>
      {search && (
        <form
          className="mx-auto max-w-2xl px-4 pb-4"
          role="search"
          onSubmit={(e) => {
            e.preventDefault();
            setSearch(false);
            router.push(`/shop?q=${encodeURIComponent(q)}`);
          }}
        >
          <input
            autoFocus
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search calligraphy, artists, verses…"
            aria-label="Search products"
            className="h-12 w-full border-b border-ink/30 bg-transparent text-lg outline-none placeholder:text-muted-foreground focus:border-emerald"
          />
        </form>
      )}
      <div className="gold-rule opacity-40" />
      <Sheet open={menu} onOpenChange={setMenu}>
        <SheetContent side="left" className="w-72 bg-paper">
          <SheetTitle className="display px-4 pt-4 text-2xl tracking-[0.3em]">{SITE.name.toUpperCase()}</SheetTitle>
          <nav className="grid gap-1 p-4" aria-label="Mobile">
            {[...NAV, { href: "/wishlist", label: "Wishlist" }, { href: "/sell", label: "Sell with us" }].map((n) => (
              <Link key={n.href} href={n.href} onClick={() => setMenu(false)} className="display py-2 text-2xl">
                {n.label}
              </Link>
            ))}
          </nav>
        </SheetContent>
      </Sheet>
    </header>
  );
}
