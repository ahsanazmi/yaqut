"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { SlidersHorizontal, X } from "lucide-react";
import { ProductCard } from "@/components/commerce/product-card";
import { EmptyState, ErrorState, NativeSelect, Pagination } from "@/components/dashboard/ui";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api/client";
import { money, titleCase } from "@/lib/format";
import type { Category, Paged, ProductCard as Card } from "@/lib/types";

type Listing = Paged<Card> & { category: Category | null; facets: { min_price_paise: number; max_price_paise: number } | null };

const SCRIPTS = ["naskh", "thuluth", "diwani", "kufic", "nastaliq", "ruqah", "modern"];
const LANGS = ["arabic", "urdu", "persian", "english"];
const SORTS = [
  ["relevance", "Recommended"],
  ["newest", "Newest"],
  ["popular", "Most popular"],
  ["rating", "Top rated"],
  ["price_asc", "Price: low to high"],
  ["price_desc", "Price: high to low"],
];
const PAGE_SIZE = 24;

export function ProductListing({ category, store }: { category?: string; store?: string }) {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const [open, setOpen] = useState(false);

  const get = (k: string) => params.get(k) ?? "";
  const getAll = (k: string) => params.getAll(k);
  const page = Number(get("page") || 1);

  function setParam(updates: Record<string, string | string[] | null>) {
    const next = new URLSearchParams(params.toString());
    for (const [k, v] of Object.entries(updates)) {
      next.delete(k);
      if (Array.isArray(v)) v.forEach((x) => next.append(k, x));
      else if (v) next.set(k, v);
    }
    if (!("page" in updates)) next.delete("page");
    router.replace(`${pathname}?${next.toString()}`, { scroll: false });
  }
  function toggleIn(k: string, value: string) {
    const cur = getAll(k);
    setParam({ [k]: cur.includes(value) ? cur.filter((x) => x !== value) : [...cur, value] });
  }

  const query = {
    q: get("q"),
    category: category ?? get("category"),
    store,
    sort: get("sort") || "relevance",
    min_price: get("min") ? Number(get("min")) * 100 : undefined,
    max_price: get("max") ? Number(get("max")) * 100 : undefined,
    script: getAll("script"),
    language: getAll("language"),
    product_type: get("type"),
    customizable: get("custom") ? true : undefined,
    in_stock: get("instock") ? true : undefined,
    page,
    page_size: PAGE_SIZE,
  };
  const list = useQuery({
    queryKey: ["products", query],
    queryFn: () => api<Listing>("/products", { query }),
    placeholderData: keepPreviousData,
  });
  const activeFilters = ["min", "max", "script", "language", "type", "custom", "instock"].some((k) => params.has(k));

  const filters = (
    <div className="grid gap-8 text-sm">
      <div>
        <p className="eyebrow mb-3">Price (₹)</p>
        <form
          className="flex items-center gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            const fd = new FormData(e.currentTarget);
            setParam({ min: String(fd.get("min") || ""), max: String(fd.get("max") || "") });
          }}
        >
          <Input name="min" type="number" min="0" defaultValue={get("min")} placeholder={list.data?.facets ? String(Math.floor(list.data.facets.min_price_paise / 100)) : "Min"} className="h-9 bg-white" aria-label="Minimum price" />
          <span>-</span>
          <Input name="max" type="number" min="0" defaultValue={get("max")} placeholder={list.data?.facets ? String(Math.ceil(list.data.facets.max_price_paise / 100)) : "Max"} className="h-9 bg-white" aria-label="Maximum price" />
          <Button size="sm" variant="outline" type="submit">Go</Button>
        </form>
      </div>
      <fieldset>
        <legend className="eyebrow mb-3">Script</legend>
        <div className="grid gap-2">
          {SCRIPTS.map((s) => (
            <label key={s} className="flex items-center gap-2">
              <Checkbox checked={getAll("script").includes(s)} onCheckedChange={() => toggleIn("script", s)} /> {titleCase(s)}
            </label>
          ))}
        </div>
      </fieldset>
      <fieldset>
        <legend className="eyebrow mb-3">Language</legend>
        <div className="grid gap-2">
          {LANGS.map((s) => (
            <label key={s} className="flex items-center gap-2">
              <Checkbox checked={getAll("language").includes(s)} onCheckedChange={() => toggleIn("language", s)} /> {titleCase(s)}
            </label>
          ))}
        </div>
      </fieldset>
      <fieldset>
        <legend className="eyebrow mb-3">Availability</legend>
        <div className="grid gap-2">
          <label className="flex items-center gap-2"><Checkbox checked={!!get("instock")} onCheckedChange={(v) => setParam({ instock: v ? "1" : null })} /> In stock</label>
          <label className="flex items-center gap-2"><Checkbox checked={!!get("custom")} onCheckedChange={(v) => setParam({ custom: v ? "1" : null })} /> Personalisable</label>
          <label className="flex items-center gap-2"><Checkbox checked={get("type") === "made_to_order"} onCheckedChange={(v) => setParam({ type: v ? "made_to_order" : null })} /> Made to order</label>
          <label className="flex items-center gap-2"><Checkbox checked={get("type") === "digital"} onCheckedChange={(v) => setParam({ type: v ? "digital" : null })} /> Digital download</label>
        </div>
      </fieldset>
      {activeFilters && (
        <Button variant="ghost" className="justify-start px-0 text-burgundy" onClick={() => setParam({ min: null, max: null, script: null, language: null, type: null, custom: null, instock: null })}>
          <X /> Clear filters
        </Button>
      )}
    </div>
  );

  return (
    <div className="grid gap-8 lg:grid-cols-[220px_1fr]">
      <aside className="hidden lg:block">{filters}</aside>
      <Sheet open={open} onOpenChange={setOpen}>
        <SheetContent side="left" className="w-80 overflow-y-auto bg-paper p-6">
          <SheetTitle className="display mb-6 text-2xl">Filters</SheetTitle>
          {filters}
        </SheetContent>
      </Sheet>
      <div>
        <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-muted-foreground" aria-live="polite">
            {list.data ? `${list.data.total} ${list.data.total === 1 ? "piece" : "pieces"}` : " "}
            {get("q") && <> for “{get("q")}”</>}
            {list.data?.facets && list.data.total > 0 && !activeFilters && (
              <span className="hidden sm:inline"> · {money(list.data.facets.min_price_paise)} to {money(list.data.facets.max_price_paise)}</span>
            )}
          </p>
          <div className="flex items-center gap-2">
            <Button variant="outline" size="sm" className="lg:hidden" onClick={() => setOpen(true)}>
              <SlidersHorizontal /> Filters
            </Button>
            <NativeSelect aria-label="Sort by" value={get("sort") || "relevance"} onChange={(e) => setParam({ sort: e.target.value })} className="h-9 w-48">
              {SORTS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </NativeSelect>
          </div>
        </div>
        {list.isLoading ? (
          <div className="grid grid-cols-2 gap-x-5 gap-y-10 md:grid-cols-3 xl:grid-cols-4">
            {Array.from({ length: 8 }).map((_, i) => (
              <div key={i} className="space-y-3"><Skeleton className="aspect-[4/5] w-full" /><Skeleton className="h-4 w-3/4" /><Skeleton className="h-4 w-1/3" /></div>
            ))}
          </div>
        ) : list.error ? (
          <ErrorState error={list.error} retry={() => list.refetch()} />
        ) : !list.data?.items.length ? (
          <EmptyState title="No pieces found" description="Try removing a filter or searching for something else." />
        ) : (
          <div className={`grid grid-cols-2 gap-x-5 gap-y-10 md:grid-cols-3 xl:grid-cols-4 ${list.isFetching ? "opacity-70" : ""}`}>
            {list.data.items.map((p, i) => <ProductCard key={p.id} product={p} priority={i < 4} />)}
          </div>
        )}
        {list.data && (
          <Pagination page={page} pageSize={PAGE_SIZE} total={list.data.total} onPage={(p) => { setParam({ page: String(p) }); window.scrollTo({ top: 0 }); }} />
        )}
      </div>
    </div>
  );
}
