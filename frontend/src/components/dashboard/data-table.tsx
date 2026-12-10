"use client";

import { cn } from "@/lib/utils";

export type Column<T> = {
  header: React.ReactNode;
  cell: (row: T) => React.ReactNode;
  align?: "left" | "right";
  className?: string;
};

/** Plain, accessible table in the dashboard style. Loading/empty states are the caller's job. */
export function DataTable<T>({
  rows,
  columns,
  rowKey,
  className,
}: {
  rows: T[];
  columns: Column<T>[];
  rowKey: (row: T) => string | number;
  className?: string;
}) {
  return (
    <div className={cn("overflow-x-auto rounded-lg border bg-card", className)}>
      <table className="w-full text-sm">
        <thead className="border-b bg-paper text-left text-xs text-muted-foreground">
          <tr>
            {columns.map((c, i) => (
              <th key={i} scope="col" className={cn("p-3 font-medium whitespace-nowrap", c.align === "right" && "text-right")}>
                {c.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y">
          {rows.map((r) => (
            <tr key={rowKey(r)} className="hover:bg-muted/30">
              {columns.map((c, i) => (
                <td key={i} className={cn("p-3 align-top", c.align === "right" && "text-right tabular-nums", c.className)}>
                  {c.cell(r)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
