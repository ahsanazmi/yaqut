"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ErrorState, LoadingRows, NativeSelect } from "@/components/dashboard/ui";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useCategoryOptions } from "@/hooks/use-admin-options";
import { api } from "@/lib/api/client";
import type { MarketplaceInfo } from "@/lib/marketplace-types";

type ExtCategory = { id: string; name: string; required_attributes: string[] };
type Mapping = { id: string; category_id: number; category_name: string; external_category_id: string; external_category_name: string; attribute_defaults: Record<string, string> };

function MappingRow({ code, category, mapping, external }: { code: string; category: { id: number; name: string }; mapping?: Mapping; external: ExtCategory[] }) {
  const qc = useQueryClient();
  const [ext, setExt] = useState(mapping?.external_category_id ?? "");
  const [defaults, setDefaults] = useState<Record<string, string>>(mapping?.attribute_defaults ?? {});
  const required = external.find((e) => e.id === ext)?.required_attributes ?? [];
  const save = useMutation({
    mutationFn: () => api(`/admin/marketplaces/${code}/mappings`, { method: "PUT", body: { category_id: category.id, external_category_id: ext, attribute_defaults: defaults } }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["admin-mkt", "mappings", code] }); toast.success(`${category.name} mapped`); },
    onError: (e) => toast.error(e.message),
  });
  const remove = useMutation({
    mutationFn: () => api(`/admin/marketplaces/${code}/mappings/${mapping!.id}`, { method: "DELETE" }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["admin-mkt", "mappings", code] }); setExt(""); setDefaults({}); toast.success("Mapping removed"); },
  });
  return (
    <tr className="align-top">
      <td className="p-3 font-medium">{category.name}</td>
      <td className="p-3">
        <NativeSelect aria-label={`${category.name} marketplace category`} value={ext} onChange={(e) => setExt(e.target.value)} className="h-9">
          <option value="">Not mapped</option>
          {external.map((e) => <option key={e.id} value={e.id}>{e.name}</option>)}
        </NativeSelect>
      </td>
      <td className="p-3">
        {required.length === 0 ? <span className="text-xs text-muted-foreground">{ext ? "No required attributes" : "-"}</span> : (
          <div className="grid gap-1.5">
            {required.map((attr) => (
              <label key={attr} className="flex items-center gap-2 text-xs">
                <span className="w-20 shrink-0 text-muted-foreground">{attr}</span>
                <Input value={defaults[attr] ?? ""} onChange={(e) => setDefaults((d) => ({ ...d, [attr]: e.target.value }))} placeholder="Default (seller can override)" className="h-8 bg-white" />
              </label>
            ))}
          </div>
        )}
      </td>
      <td className="p-3 text-right">
        <div className="flex justify-end gap-2">
          <Button size="sm" disabled={!ext || save.isPending} onClick={() => save.mutate()}>Save</Button>
          {mapping && <Button size="sm" variant="ghost" disabled={remove.isPending} onClick={() => remove.mutate()}>Clear</Button>}
        </div>
      </td>
    </tr>
  );
}

export function AdminMappings({ marketplaces }: { marketplaces: MarketplaceInfo[] }) {
  const withAdapter = marketplaces.filter((m) => m.has_adapter);
  const [code, setCode] = useState(withAdapter[0]?.code ?? "");
  const cats = useCategoryOptions();
  const external = useQuery({ queryKey: ["admin-mkt", "ext-cats", code], queryFn: () => api<ExtCategory[]>(`/admin/marketplaces/${code}/categories`), enabled: !!code });
  const mappings = useQuery({ queryKey: ["admin-mkt", "mappings", code], queryFn: () => api<Mapping[]>(`/admin/marketplaces/${code}/mappings`), enabled: !!code });
  if (!withAdapter.length) return <p className="text-sm text-muted-foreground">No marketplace has an integration yet.</p>;
  const loading = cats.isLoading || external.isLoading || mappings.isLoading;
  const err = cats.error ?? external.error ?? mappings.error;
  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <NativeSelect aria-label="Marketplace" value={code} onChange={(e) => setCode(e.target.value)} className="h-9 w-64">
          {withAdapter.map((m) => <option key={m.code} value={m.code}>{m.name}</option>)}
        </NativeSelect>
        <p className="text-sm text-muted-foreground">Products in unmapped categories cannot be listed on this marketplace.</p>
      </div>
      {loading ? <LoadingRows /> : err ? <ErrorState error={err} /> : (
        <div className="overflow-x-auto rounded-lg border bg-card">
          <table className="w-full text-sm">
            <thead className="border-b bg-paper text-left text-xs text-muted-foreground">
              <tr><th className="p-3 font-medium">Our category</th><th className="p-3 font-medium">Marketplace category</th><th className="p-3 font-medium">Required attributes</th><th className="p-3" /></tr>
            </thead>
            <tbody className="divide-y">
              {cats.data?.map((c) => (
                <MappingRow key={`${code}-${c.id}-${mappings.dataUpdatedAt}`} code={code} category={c} mapping={mappings.data?.find((m) => m.category_id === c.id)} external={external.data ?? []} />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
