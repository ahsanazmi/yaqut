"use client";

import { useState } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Activity } from "lucide-react";
import { DataTable } from "@/components/dashboard/data-table";
import { EmptyState, ErrorState, FilterTabs, LoadingRows, Pagination, StatusBadge } from "@/components/dashboard/ui";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { api } from "@/lib/api/client";
import { fmtDateTime } from "@/lib/format";
import { JOB_LABEL, type SyncJob, type SyncLog } from "@/lib/marketplace-types";
import type { Paged } from "@/lib/types";

function LogsDialog({ basePath, job, onClose }: { basePath: string; job: SyncJob | null; onClose: () => void }) {
  const q = useQuery({
    queryKey: ["mkt-logs", basePath, job?.id],
    queryFn: () => api<SyncLog[]>(`${basePath}/${job!.id}/logs`),
    enabled: !!job,
  });
  return (
    <Dialog open={!!job} onOpenChange={(v) => !v && onClose()}>
      <DialogContent className="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{job ? JOB_LABEL[job.job_type] ?? job.job_type : ""}</DialogTitle>
          <DialogDescription>Request and response summaries. Credentials and buyer contact details are never logged.</DialogDescription>
        </DialogHeader>
        <div className="grid max-h-[60vh] gap-3 overflow-y-auto">
          {q.isLoading ? <LoadingRows rows={2} /> : !q.data?.length ? <p className="text-sm text-muted-foreground">No calls recorded yet.</p> : q.data.map((l) => (
            <div key={l.id} className="rounded-md border p-3 text-xs">
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                <span className="flex items-center gap-2">
                  <StatusBadge status={l.ok ? "succeeded" : "failed"} />
                  <span className="text-muted-foreground">HTTP {l.status_code ?? "-"} · {l.duration_ms} ms</span>
                </span>
                <span className="text-muted-foreground">{fmtDateTime(l.created_at)}</span>
              </div>
              {l.error && <p className="mb-2 text-destructive">{l.error}</p>}
              <div className="grid gap-2 md:grid-cols-2">
                <pre className="overflow-auto rounded bg-paper p-2">{JSON.stringify(l.request, null, 2)}</pre>
                <pre className="overflow-auto rounded bg-paper p-2">{JSON.stringify(l.response, null, 2)}</pre>
              </div>
            </div>
          ))}
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** The sync queue: every external call with attempts, errors, manual retry and logs. */
export function JobsTable({ basePath, queryKey }: { basePath: string; queryKey: string }) {
  const qc = useQueryClient();
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const [viewing, setViewing] = useState<SyncJob | null>(null);
  const q = useQuery({
    queryKey: [queryKey, "jobs", status, page],
    queryFn: () => api<Paged<SyncJob>>(basePath, { query: { status, page, page_size: 25 } }),
    placeholderData: keepPreviousData,
    refetchInterval: 10_000,
  });
  const retry = useMutation({
    mutationFn: (id: string) => api(`${basePath}/${id}/retry`, { method: "POST" }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: [queryKey] }); toast.success("Queued for retry"); },
    onError: (e) => toast.error(e.message),
  });
  return (
    <>
      <div className="mb-4">
        <FilterTabs
          value={status}
          onChange={(v) => { setStatus(v); setPage(1); }}
          options={[{ value: "", label: "All" }, { value: "queued", label: "Queued" }, { value: "failed", label: "Failed" }, { value: "dead", label: "Gave up" }, { value: "succeeded", label: "Succeeded" }]}
        />
      </div>
      {q.isLoading ? <LoadingRows /> : q.error ? <ErrorState error={q.error} retry={() => q.refetch()} /> : !q.data?.items.length ? (
        <EmptyState icon={Activity} title="No sync activity" description="Connecting an account, publishing and stock changes all appear here." />
      ) : (
        <DataTable
          rows={q.data.items}
          rowKey={(j) => j.id}
          columns={[
            { header: "Created", cell: (j) => <span className="whitespace-nowrap text-muted-foreground">{fmtDateTime(j.created_at)}</span> },
            { header: "Account", cell: (j) => j.account_name ?? "-" },
            { header: "Job", cell: (j) => JOB_LABEL[j.job_type] ?? j.job_type },
            {
              header: "Status",
              cell: (j) => (
                <>
                  <StatusBadge status={j.status === "dead" ? "failed" : j.status} />
                  {j.status === "queued" && j.attempts > 0 && <div className="mt-1 text-xs text-muted-foreground">Retry {fmtDateTime(j.next_attempt_at)}</div>}
                  {j.status === "dead" && <div className="mt-1 text-xs text-muted-foreground">Gave up after {j.attempts} attempts</div>}
                </>
              ),
            },
            { header: "Attempts", align: "right", cell: (j) => `${j.attempts}/${j.max_attempts}` },
            { header: "Last error", cell: (j) => <span className="text-xs text-destructive">{j.last_error ?? ""}</span> },
            {
              header: "",
              align: "right",
              cell: (j) => (
                <div className="flex justify-end gap-2">
                  <Button size="sm" variant="ghost" onClick={() => setViewing(j)}>Logs</Button>
                  {(j.status === "failed" || j.status === "dead") && (
                    <Button size="sm" variant="outline" disabled={retry.isPending} onClick={() => retry.mutate(j.id)}>Retry</Button>
                  )}
                </div>
              ),
            },
          ]}
        />
      )}
      {q.data && <Pagination page={page} pageSize={25} total={q.data.total} onPage={setPage} />}
      <LogsDialog basePath={basePath} job={viewing} onClose={() => setViewing(null)} />
    </>
  );
}
