"use client";

import Image from "next/image";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ArrowDown, ArrowUp, ImagePlus, Plus, Trash2, X } from "lucide-react";
import { Field, FormError, SubmitButton } from "@/components/form";
import { NativeSelect, Panel, Spinner, StatusBadge } from "@/components/dashboard/ui";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { api, ApiError } from "@/lib/api/client";
import { paiseToRupees, rupeesToPaise, titleCase } from "@/lib/format";
import type { Category, CustomField, Product, StockDisplay } from "@/lib/types";

type Opt = { name: string; values: string[] };
type VRow = {
  id?: string;
  key: string;
  option1: string | null;
  option2: string | null;
  option3: string | null;
  sku: string;
  price: string;
  compare: string;
  weight_grams: string;
  length_mm: string;
  width_mm: string;
  height_mm: string;
  stock: string;
  tracking_mode: "tracked" | "made_to_order" | "unlimited";
  low_stock_threshold: string;
  is_active: boolean;
};

const SCRIPTS = ["naskh", "thuluth", "diwani", "kufic", "nastaliq", "ruqah", "maghrebi", "modern", "other"];
const LANGS = ["arabic", "urdu", "persian", "english", "other"];

function combos(options: Opt[]): (string | null)[][] {
  const valid = options.filter((o) => o.name.trim() && o.values.length);
  if (!valid.length) return [[null, null, null]];
  let out: string[][] = [[]];
  for (const o of valid) out = out.flatMap((c) => o.values.map((v) => [...c, v]));
  return out.map((c) => [c[0] ?? null, c[1] ?? null, c[2] ?? null]);
}

const keyOf = (c: (string | null)[]) => c.map((x) => x ?? "").join("|");

function blankRow(c: (string | null)[], base?: VRow): VRow {
  return {
    key: keyOf(c),
    option1: c[0],
    option2: c[1],
    option3: c[2],
    sku: "",
    price: base?.price ?? "",
    compare: base?.compare ?? "",
    weight_grams: base?.weight_grams ?? "",
    length_mm: base?.length_mm ?? "",
    width_mm: base?.width_mm ?? "",
    height_mm: base?.height_mm ?? "",
    stock: base?.stock ?? "1",
    tracking_mode: base?.tracking_mode ?? "tracked",
    low_stock_threshold: base?.low_stock_threshold ?? "1",
    is_active: true,
  };
}

const n = (s: string) => (s.trim() === "" ? null : Number(s));

export function ProductForm({ product }: { product?: Product }) {
  const router = useRouter();
  const qc = useQueryClient();
  const categories = useQuery({ queryKey: ["categories"], queryFn: () => api<Category[]>("/categories") });

  const [title, setTitle] = useState(product?.title ?? "");
  const [subtitle, setSubtitle] = useState(product?.subtitle ?? "");
  const [description, setDescription] = useState(product?.description ?? "");
  const [categoryId, setCategoryId] = useState<string>(product ? String(product.category.id) : "");
  const [productType, setProductType] = useState(product?.product_type ?? "physical");
  const [script, setScript] = useState(product?.script_style ?? "");
  const [language, setLanguage] = useState(product?.language ?? "");
  const [materials, setMaterials] = useState(product?.materials ?? "");
  const [hsn, setHsn] = useState(product?.hsn_code ?? "");
  const [taxPct, setTaxPct] = useState(product ? String(product.tax_rate_bps / 100) : "0");
  const [leadTime, setLeadTime] = useState(String(product?.lead_time_days ?? 2));
  const [returnable, setReturnable] = useState(product?.is_returnable ?? true);
  const [featured, setFeatured] = useState(product?.is_featured ?? false);
  const [care, setCare] = useState(product?.care_instructions ?? "");
  const [shippingNote, setShippingNote] = useState(product?.shipping_note ?? "");
  const [stockDisplay, setStockDisplay] = useState<StockDisplay>(product?.stock_display ?? "low_stock");
  const [seoTitle, setSeoTitle] = useState(product?.seo_title ?? "");
  const [seoDescription, setSeoDescription] = useState(product?.seo_description ?? "");
  const [tags, setTags] = useState((product?.tags ?? []).join(", "));
  const [options, setOptions] = useState<Opt[]>(product?.options ?? []);
  const [customFields, setCustomFields] = useState<CustomField[]>(product?.custom_fields ?? []);
  const [rows, setRows] = useState<VRow[]>(() =>
    product
      ? product.variants.map((v) => ({
          id: v.id,
          key: keyOf([v.option1, v.option2, v.option3]),
          option1: v.option1,
          option2: v.option2,
          option3: v.option3,
          sku: v.sku,
          price: paiseToRupees(v.price_paise),
          compare: paiseToRupees(v.compare_at_price_paise),
          weight_grams: v.weight_grams?.toString() ?? "",
          length_mm: v.length_mm?.toString() ?? "",
          width_mm: v.width_mm?.toString() ?? "",
          height_mm: v.height_mm?.toString() ?? "",
          stock: String(v.stock ?? 0),
          tracking_mode: v.tracking_mode,
          low_stock_threshold: String(v.low_stock_threshold ?? 1),
          is_active: v.is_active,
        }))
      : [blankRow([null, null, null])],
  );
  const [error, setError] = useState<string | null>(null);
  const [problems, setProblems] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);

  // Keep variant rows in sync with the option matrix, preserving edited rows.
  const visibleRows = useMemo(() => {
    const byKey = new Map(rows.map((r) => [r.key, r]));
    const first = rows[0];
    return combos(options).map((c) => byKey.get(keyOf(c)) ?? blankRow(c, first));
  }, [options, rows]);

  function updateRow(key: string, patch: Partial<VRow>) {
    setRows((prev) => {
      const map = new Map(prev.map((r) => [r.key, r]));
      const current = map.get(key) ?? visibleRows.find((r) => r.key === key)!;
      map.set(key, { ...current, ...patch });
      return Array.from(map.values());
    });
  }

  function payload() {
    const physical = productType !== "digital";
    return {
      title,
      subtitle: subtitle || null,
      description,
      category_id: Number(categoryId),
      product_type: productType,
      script_style: script || null,
      language: language || null,
      materials: materials || null,
      care_instructions: care.trim() || null,
      shipping_note: shippingNote.trim() || null,
      stock_display: stockDisplay,
      seo_title: seoTitle.trim() || null,
      seo_description: seoDescription.trim() || null,
      is_featured: featured,
      hsn_code: hsn || null,
      tax_rate_bps: Math.round(Number(taxPct || 0) * 100),
      lead_time_days: Number(leadTime || 0),
      is_returnable: returnable,
      tags: tags.split(",").map((t) => t.trim()).filter(Boolean),
      options: options.filter((o) => o.name.trim() && o.values.length),
      custom_fields: customFields,
      variants: visibleRows.map((r) => ({
        id: r.id,
        sku: r.sku,
        option1: r.option1,
        option2: r.option2,
        option3: r.option3,
        price_paise: rupeesToPaise(r.price || 0),
        compare_at_price_paise: r.compare ? rupeesToPaise(r.compare) : null,
        weight_grams: physical ? n(r.weight_grams) : null,
        length_mm: physical ? n(r.length_mm) : null,
        width_mm: physical ? n(r.width_mm) : null,
        height_mm: physical ? n(r.height_mm) : null,
        stock: Number(r.stock || 0),
        tracking_mode: productType === "digital" ? "unlimited" : productType === "made_to_order" ? "made_to_order" : r.tracking_mode,
        low_stock_threshold: Number(r.low_stock_threshold || 0),
        is_active: r.is_active,
      })),
    };
  }

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      const saved = await api<Product>(product ? `/admin/products/${product.id}` : "/admin/products", {
        method: product ? "PUT" : "POST",
        body: payload(),
      });
      qc.setQueryData(["admin", "product", saved.id], saved);
      qc.invalidateQueries({ queryKey: ["admin", "products"] });
      toast.success(product ? "Product saved" : "Draft created. Now add images.");
      if (!product) router.replace(`/admin/products/${saved.id}`);
    } catch (err) {
      if (err instanceof ApiError) {
        const msgs = err.problem.errors?.map((x) => x.msg.replace(/^Value error, /, "")) ?? [];
        setError(msgs.length ? msgs.join(" · ") : err.message);
      } else setError("Could not save the product");
    } finally {
      setSaving(false);
    }
  }

  async function action(path: string, label: string) {
    if (!product) return;
    setProblems([]);
    try {
      const saved = await api<Product>(`/admin/products/${product.id}/${path}`, { method: "POST" });
      qc.setQueryData(["admin", "product", saved.id], saved);
      qc.invalidateQueries({ queryKey: ["admin", "products"] });
      toast.success(label);
    } catch (err) {
      if (err instanceof ApiError) {
        const p = (err.problem as unknown as { problems?: string[] }).problems;
        if (p) setProblems(p);
        toast.error(err.message);
      }
    }
  }

  async function archive() {
    if (!product || !confirm("Archive this product? It will be removed from the shop; order history keeps it.")) return;
    await api(`/admin/products/${product.id}`, { method: "DELETE" });
    qc.invalidateQueries({ queryKey: ["admin", "products"] });
    toast.success("Product archived");
    router.replace("/admin/products");
  }

  return (
    <form onSubmit={save} className="grid gap-6 lg:grid-cols-[1fr_320px]">
      <div className="grid gap-6">
        <FormError message={error} />
        <Panel title="Details">
          <div className="grid gap-4">
            <Field label="Title" name="title">
              <Input id="title" value={title} onChange={(e) => setTitle(e.target.value)} required minLength={3} maxLength={160} className="h-10 bg-white" />
            </Field>
            <Field label="Calligraphy text (Arabic / Urdu, optional)" name="subtitle" hint="Shown under the title, right-to-left">
              <Input id="subtitle" dir="rtl" value={subtitle} onChange={(e) => setSubtitle(e.target.value)} className="text-arabic h-11 bg-white text-lg" />
            </Field>
            <Field label="Description" name="description" hint="Basic formatting allowed: <p>, <strong>, <em>, lists. Scripts are removed.">
              <Textarea id="description" rows={8} value={description} onChange={(e) => setDescription(e.target.value)} className="bg-white" />
            </Field>
            <div className="grid gap-4 sm:grid-cols-3">
              <Field label="Category" name="category">
                <NativeSelect id="category" value={categoryId} onChange={(e) => setCategoryId(e.target.value)} required>
                  <option value="" disabled>Select…</option>
                  {categories.data?.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                </NativeSelect>
              </Field>
              <Field label="Script style" name="script">
                <NativeSelect id="script" value={script} onChange={(e) => setScript(e.target.value)}>
                  <option value="">-</option>
                  {SCRIPTS.map((s) => <option key={s} value={s}>{titleCase(s)}</option>)}
                </NativeSelect>
              </Field>
              <Field label="Language" name="language">
                <NativeSelect id="language" value={language} onChange={(e) => setLanguage(e.target.value)}>
                  <option value="">-</option>
                  {LANGS.map((s) => <option key={s} value={s}>{titleCase(s)}</option>)}
                </NativeSelect>
              </Field>
            </div>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Materials" name="materials">
                <Input id="materials" value={materials} onChange={(e) => setMaterials(e.target.value)} placeholder="Canvas, acrylic, 24k gold leaf" className="h-10 bg-white" />
              </Field>
              <Field label="Tags (comma separated)" name="tags">
                <Input id="tags" value={tags} onChange={(e) => setTags(e.target.value)} placeholder="ayatul kursi, gold, living room" className="h-10 bg-white" />
              </Field>
            </div>
            <Field label="Care instructions" name="care">
              <Textarea id="care" value={care} onChange={(e) => setCare(e.target.value)} rows={2} maxLength={2000} placeholder="Dust with a soft dry cloth. Keep away from damp walls." className="bg-white" />
            </Field>
            <Field label="Shipping note" name="shipnote">
              <Input id="shipnote" value={shippingNote} onChange={(e) => setShippingNote(e.target.value)} maxLength={300} placeholder="Packed in a wooden crate; ships in 2–3 days" className="h-10 bg-white" />
            </Field>
          </div>
        </Panel>

        {product && <ImagesPanel product={product} />}

        <Panel title="Options" description="Add up to 3 options such as Size, Frame type or Colour. Variants are generated automatically.">
          <div className="grid gap-3">
            {options.map((o, i) => (
              <div key={i} className="grid gap-2 rounded-md border bg-paper p-3 sm:grid-cols-[180px_1fr_auto]">
                <Input
                  aria-label="Option name"
                  value={o.name}
                  placeholder="Size"
                  onChange={(e) => setOptions(options.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)))}
                  className="bg-white"
                />
                <Input
                  aria-label="Option values"
                  defaultValue={o.values.join(", ")}
                  placeholder="A4, A3, A2 (comma separated)"
                  onBlur={(e) => {
                    const values = Array.from(new Set(e.target.value.split(",").map((v) => v.trim()).filter(Boolean)));
                    setOptions(options.map((x, j) => (j === i ? { ...x, values } : x)));
                  }}
                  className="bg-white"
                />
                <Button type="button" variant="ghost" size="icon" aria-label="Remove option" onClick={() => setOptions(options.filter((_, j) => j !== i))}>
                  <X />
                </Button>
              </div>
            ))}
            {options.length < 3 && (
              <Button type="button" variant="outline" className="w-fit" onClick={() => setOptions([...options, { name: "", values: [] }])}>
                <Plus /> Add option
              </Button>
            )}
          </div>
        </Panel>

        <Panel title="Pricing, stock & shipping" description="Prices in ₹ (tax-inclusive). Weight in grams, dimensions of the packed item in mm. Stock for a new variant is its opening stock; after that, change it in Inventory so every movement is recorded.">
          <div className="-mx-5 overflow-x-auto px-5">
            <table className="w-full min-w-[900px] text-sm">
              <thead className="text-left text-xs text-muted-foreground">
                <tr>
                  <th className="pb-2 font-normal">Variant</th>
                  <th className="pb-2 font-normal">SKU</th>
                  <th className="pb-2 font-normal">Price ₹</th>
                  <th className="pb-2 font-normal">MRP ₹</th>
                  {productType === "physical" && <th className="pb-2 font-normal">Stock</th>}
                  {productType !== "digital" && <th className="pb-2 font-normal">Weight g</th>}
                  {productType !== "digital" && <th className="pb-2 font-normal">L × W × H mm</th>}
                  <th className="pb-2 font-normal">Active</th>
                </tr>
              </thead>
              <tbody>
                {visibleRows.map((r) => (
                  <tr key={r.key} className="border-t align-top">
                    <td className="py-2 pr-2 whitespace-nowrap">{[r.option1, r.option2, r.option3].filter(Boolean).join(" / ") || "Default"}</td>
                    <td className="py-2 pr-2"><Input aria-label="SKU" value={r.sku} required onChange={(e) => updateRow(r.key, { sku: e.target.value })} className="w-32 bg-white" /></td>
                    <td className="py-2 pr-2"><Input aria-label="Price" type="number" min="1" step="0.01" required value={r.price} onChange={(e) => updateRow(r.key, { price: e.target.value })} className="w-28 bg-white" /></td>
                    <td className="py-2 pr-2"><Input aria-label="MRP" type="number" min="0" step="0.01" value={r.compare} onChange={(e) => updateRow(r.key, { compare: e.target.value })} className="w-28 bg-white" /></td>
                    {productType === "physical" && (
                      <td className="py-2 pr-2">
                        {r.id ? (
                          <Link href={`/admin/inventory?q=${encodeURIComponent(r.sku)}`} className="text-sm tabular-nums text-burgundy hover:underline" title="Stock changes are recorded in Inventory">
                            {r.stock}
                          </Link>
                        ) : (
                          <Input aria-label="Opening stock" type="number" min="0" value={r.stock} onChange={(e) => updateRow(r.key, { stock: e.target.value })} className="w-20 bg-white" />
                        )}
                      </td>
                    )}
                    {productType !== "digital" && (
                      <td className="py-2 pr-2"><Input aria-label="Weight" type="number" min="1" value={r.weight_grams} onChange={(e) => updateRow(r.key, { weight_grams: e.target.value })} className="w-24 bg-white" /></td>
                    )}
                    {productType !== "digital" && (
                      <td className="py-2 pr-2">
                        <div className="flex gap-1">
                          {(["length_mm", "width_mm", "height_mm"] as const).map((k) => (
                            <Input key={k} aria-label={k} type="number" min="1" value={r[k]} onChange={(e) => updateRow(r.key, { [k]: e.target.value })} className="w-20 bg-white" />
                          ))}
                        </div>
                      </td>
                    )}
                    <td className="py-2"><Switch checked={r.is_active} onCheckedChange={(v) => updateRow(r.key, { is_active: !!v })} aria-label="Active" /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>

        <Panel title="Personalisation" description="Let buyers add custom text (e.g. a name in Arabic) or choose dimensions. Personalised items are non-returnable.">
          <div className="grid gap-3">
            {customFields.map((f, i) => (
              <div key={i} className="grid gap-2 rounded-md border bg-paper p-3 sm:grid-cols-[1fr_140px_120px_auto]">
                <Input aria-label="Field label" value={f.label} placeholder="Name to write" onChange={(e) => setCustomFields(customFields.map((x, j) => (j === i ? { ...x, label: e.target.value } : x)))} className="bg-white" />
                <NativeSelect aria-label="Field type" value={f.field_type} onChange={(e) => setCustomFields(customFields.map((x, j) => (j === i ? { ...x, field_type: e.target.value as CustomField["field_type"] } : x)))}>
                  <option value="text">Short text</option>
                  <option value="textarea">Long text</option>
                  <option value="select">Choice</option>
                  <option value="dimensions">Dimensions</option>
                </NativeSelect>
                <Input aria-label="Extra price" type="number" min="0" placeholder="+₹" value={paiseToRupees(f.price_delta_paise) || ""} onChange={(e) => setCustomFields(customFields.map((x, j) => (j === i ? { ...x, price_delta_paise: rupeesToPaise(e.target.value || 0) } : x)))} className="bg-white" />
                <Button type="button" variant="ghost" size="icon" aria-label="Remove field" onClick={() => setCustomFields(customFields.filter((_, j) => j !== i))}><Trash2 /></Button>
                {f.field_type === "select" && (
                  <Input className="bg-white sm:col-span-4" placeholder="Choices, comma separated" defaultValue={f.choices.join(", ")} onBlur={(e) => setCustomFields(customFields.map((x, j) => (j === i ? { ...x, choices: e.target.value.split(",").map((c) => c.trim()).filter(Boolean) } : x)))} />
                )}
                <div className="flex flex-wrap gap-4 text-sm sm:col-span-4">
                  <label className="flex items-center gap-2"><Switch checked={f.required} onCheckedChange={(v) => setCustomFields(customFields.map((x, j) => (j === i ? { ...x, required: !!v } : x)))} /> Required</label>
                  <label className="flex items-center gap-2"><Switch checked={f.rtl} onCheckedChange={(v) => setCustomFields(customFields.map((x, j) => (j === i ? { ...x, rtl: !!v } : x)))} /> Right-to-left (Arabic/Urdu)</label>
                </div>
              </div>
            ))}
            {customFields.length < 10 && (
              <Button type="button" variant="outline" className="w-fit" onClick={() => setCustomFields([...customFields, { label: "", field_type: "text", required: false, max_length: 60, choices: [], price_delta_paise: 0, help_text: null, rtl: true }])}>
                <Plus /> Add personalisation field
              </Button>
            )}
          </div>
        </Panel>
      </div>

      <aside className="grid content-start gap-6">
        <Panel title="Status">
          <div className="grid gap-3">
            {product ? <StatusBadge status={product.status} /> : <StatusBadge status="draft" />}
            {problems.length > 0 && (
              <ul className="list-disc pl-5 text-sm text-destructive">{problems.map((p) => <li key={p}>{p}</li>)}</ul>
            )}
            <SubmitButton pending={saving}>{product ? "Save changes" : "Create draft"}</SubmitButton>
            {product && ["draft", "inactive"].includes(product.status) && (
              <Button type="button" variant="outline" className="rounded-full" onClick={() => action("publish", "Product is live")}>Publish</Button>
            )}
            {product?.status === "active" && (
              <Button type="button" variant="outline" className="rounded-full" onClick={() => action("unpublish", "Product unpublished")}>Unpublish</Button>
            )}
            {product && (
              <Button type="button" variant="ghost" className="text-destructive" onClick={archive}><Trash2 /> Archive product</Button>
            )}
          </div>
        </Panel>
        <Panel title="Type & tax">
          <div className="grid gap-4">
            <Field label="Product type" name="ptype">
              <NativeSelect id="ptype" value={productType} onChange={(e) => setProductType(e.target.value as Product["product_type"])}>
                <option value="physical">Ready to ship (stocked)</option>
                <option value="made_to_order">Made to order</option>
                <option value="digital">Digital download</option>
              </NativeSelect>
            </Field>
            {productType !== "digital" && (
              <Field label="Dispatch time (days)" name="lead">
                <Input id="lead" type="number" min="0" max="90" value={leadTime} onChange={(e) => setLeadTime(e.target.value)} className="h-10 bg-white" />
              </Field>
            )}
            <div className="grid grid-cols-2 gap-3">
              <Field label="HSN code" name="hsn"><Input id="hsn" value={hsn} onChange={(e) => setHsn(e.target.value)} className="h-10 bg-white" /></Field>
              <Field label="GST %" name="gst"><Input id="gst" type="number" min="0" max="28" step="0.01" value={taxPct} onChange={(e) => setTaxPct(e.target.value)} className="h-10 bg-white" /></Field>
            </div>
            <label className="flex items-center gap-2 text-sm"><Switch checked={returnable} onCheckedChange={(v) => setReturnable(!!v)} /> Accept returns</label>
          </div>
        </Panel>
        <Panel title="Shop display">
          <div className="grid gap-4">
            <label className="flex items-center gap-2 text-sm"><Switch checked={featured} onCheckedChange={(v) => setFeatured(!!v)} /> Feature on the homepage</label>
            <Field label="Show stock to customers" name="stockdisplay">
              <NativeSelect id="stockdisplay" value={stockDisplay} onChange={(e) => setStockDisplay(e.target.value as StockDisplay)}>
                <option value="low_stock">Only when 3 or fewer are left</option>
                <option value="exact">Always show the quantity</option>
                <option value="in_stock_only">Only “In stock” / “Sold out”</option>
                <option value="hidden">Never show the quantity</option>
              </NativeSelect>
            </Field>
          </div>
        </Panel>
        <Panel title="Search engines">
          <div className="grid gap-4">
            <Field label="SEO title" name="seotitle" hint="Defaults to the product title">
              <Input id="seotitle" value={seoTitle} onChange={(e) => setSeoTitle(e.target.value)} maxLength={160} className="h-10 bg-white" />
            </Field>
            <Field label="SEO description" name="seodesc">
              <Textarea id="seodesc" value={seoDescription} onChange={(e) => setSeoDescription(e.target.value)} maxLength={320} rows={3} className="bg-white" />
            </Field>
          </div>
        </Panel>
      </aside>
    </form>
  );
}

function ImagesPanel({ product }: { product: Product }) {
  const qc = useQueryClient();
  const [uploading, setUploading] = useState(false);
  const set = (p: Product) => qc.setQueryData(["admin", "product", p.id], p);

  async function upload(files: FileList) {
    setUploading(true);
    try {
      for (const f of Array.from(files)) {
        const fd = new FormData();
        fd.append("file", f);
        set(await api<Product>(`/admin/products/${product.id}/images`, { method: "POST", body: fd }));
      }
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Upload failed");
    } finally {
      setUploading(false);
    }
  }
  async function move(idx: number, dir: -1 | 1) {
    const ids = product.images.map((i) => i.id);
    const j = idx + dir;
    if (j < 0 || j >= ids.length) return;
    [ids[idx], ids[j]] = [ids[j], ids[idx]];
    set(await api<Product>(`/admin/products/${product.id}/images/order`, { method: "PUT", body: { image_ids: ids } }));
  }
  async function remove(id: string) {
    try {
      set(await api<Product>(`/admin/products/${product.id}/images/${id}`, { method: "DELETE" }));
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Could not remove");
    }
  }

  return (
    <Panel title="Images" description="Up to 10 images. The first image is the cover. JPG, PNG or WebP up to 8 MB.">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {product.images.map((img, i) => (
          <div key={img.id} className="group relative aspect-[4/5] overflow-hidden rounded-md border bg-muted">
            <Image src={img.url} alt={img.alt_text ?? product.title} fill sizes="200px" className="object-cover" unoptimized />
            {i === 0 && <span className="absolute top-2 left-2 rounded-full bg-paper/90 px-2 text-[11px]">Cover</span>}
            <div className="absolute inset-x-0 bottom-0 flex justify-between bg-gradient-to-t from-black/60 p-2 opacity-0 transition group-hover:opacity-100 focus-within:opacity-100">
              <div className="flex gap-1">
                <button type="button" aria-label="Move earlier" onClick={() => move(i, -1)} className="rounded bg-paper/90 p-1"><ArrowUp className="size-3.5" /></button>
                <button type="button" aria-label="Move later" onClick={() => move(i, 1)} className="rounded bg-paper/90 p-1"><ArrowDown className="size-3.5" /></button>
              </div>
              <button type="button" aria-label="Delete image" onClick={() => remove(img.id)} className="rounded bg-paper/90 p-1 text-destructive"><Trash2 className="size-3.5" /></button>
            </div>
          </div>
        ))}
        {product.images.length < 10 && (
          <label className="flex aspect-[4/5] cursor-pointer flex-col items-center justify-center gap-2 rounded-md border border-dashed text-sm text-muted-foreground hover:bg-muted/50">
            {uploading ? <Spinner /> : <ImagePlus className="size-6" />}
            Add images
            <input type="file" multiple accept="image/jpeg,image/png,image/webp" className="sr-only" onChange={(e) => e.target.files && upload(e.target.files)} />
          </label>
        )}
      </div>
    </Panel>
  );
}
