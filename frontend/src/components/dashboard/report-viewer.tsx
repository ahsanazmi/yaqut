"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Download, FileBarChart } from "lucide-react";
import { toast } from "sonner";
import { EmptyState, ErrorState, LoadingRows, NativeSelect } from "@/components/dashboard/ui";
import { DataTable } from "@/components/dashboard/data-table";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { api } from "@/lib/api/client";
import { fmtDateTime, money } from "@/lib/format";

type ReportData = { columns: { key: string; label: string }[]; rows: Record<string, unknown>[] };

const iso = (d: Date) => d.toISOString().slice(0, 10);

function cell(key: string, v: unknown) {
  if (v === null || v === undefined || v === "") return "-";
  if (key.endsWith("_paise")) return money(Number(v));
  if (typeof v === "string" && /^\d{4}-\d{2}-\d{2}T/.test(v)) return fmtDateTime(v);
  if (typeof v === "boolean") return v ? "Yes" : "No";
  return String(v);
}

/** Runs a server report for a date range, previews it, and downloads CSV/XLSX built by the API. */
export function ReportViewer({ basePath, reports }: { basePath: string; reports: { value: string; label: string }[] }) {
  const [name, setName] = useState(reports[0].value);
  const [range, setRange] = useState(() => {
    const to = new Date();
    return { from: iso(new Date(to.getTime() - 29 * 86_400_000)), to: iso(to) };
  });
  const [downloading, setDownloading] = useState<string | null>(null);
  const query = { date_from: range.from, date_to: range.to };
  const q = useQuery({
    queryKey: ["report", basePath, name, range],
    queryFn: () => api<ReportData>(`${basePath}/${name}`, { query }),
    enabled: !!range.from && !!range.to,
  });

  async function download(format: "csv" | "xlsx") {
    setDownloading(format);
    try {
      const blob = await api<Blob>(`${basePath}/${name}`, { query: { ...query, format } });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${name}_${range.from}_${range.to}.${format}`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Download failed");
    } finally {
      setDownloading(null);
    }
  }

  const numeric = (key: string) => key.endsWith("_paise") || /(count|quantity|units|orders)$/.test(key);
  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap items-end gap-3 rounded-lg border bg-card p-4">
        <div className="grid gap-1.5">
          <Label htmlFor="report-name" className="text-xs">Report</Label>
          <NativeSelect id="report-name" value={name} onChange={(e) => setName(e.target.value)} className="h-9 w-56">
            {reports.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
          </NativeSelect>
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor="report-from" className="text-xs">From</Label>
          <Input id="report-from" type="date" value={range.from} max={range.to} onChange={(e) => setRange((r) => ({ ...r, from: e.target.value }))} className="h-9 bg-white" />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor="report-to" className="text-xs">To</Label>
          <Input id="report-to" type="date" value={range.to} min={range.from} onChange={(e) => setRange((r) => ({ ...r, to: e.target.value }))} className="h-9 bg-white" />
        </div>
        <div className="ml-auto flex gap-2">
          <Button variant="outline" size="sm" className="h-9" disabled={!!downloading || !q.data?.rows.length} onClick={() => download("csv")}>
            <Download /> {downloading === "csv" ? "Preparing…" : "CSV"}
          </Button>
          <Button variant="outline" size="sm" className="h-9" disabled={!!downloading || !q.data?.rows.length} onClick={() => download("xlsx")}>
            <Download /> {downloading === "xlsx" ? "Preparing…" : "Excel"}
          </Button>
        </div>
      </div>
      {q.isLoading ? <LoadingRows /> : q.error ? <ErrorState error={q.error} retry={() => q.refetch()} /> : !q.data?.rows.length ? (
        <EmptyState icon={FileBarChart} title="Nothing in this period" description="Try a wider date range." />
      ) : (
        <>
          <p className="text-xs text-muted-foreground">{q.data.rows.length} rows · amounts in rupees in the downloaded files</p>
          <DataTable
            rows={q.data.rows.map((r, i) => ({ ...r, __i: i }))}
            rowKey={(r) => r.__i as number}
            columns={q.data.columns.map((c) => ({
              header: c.label,
              align: numeric(c.key) ? "right" : "left",
              cell: (r: Record<string, unknown>) => cell(c.key, r[c.key]),
            }))}
          />
        </>
      )}
    </div>
  );
}
