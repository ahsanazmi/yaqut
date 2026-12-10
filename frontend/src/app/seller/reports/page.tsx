"use client";

import { PageHeader } from "@/components/dashboard/ui";
import { ReportViewer } from "@/components/dashboard/report-viewer";

const REPORTS = [
  { value: "sales-by-day", label: "Sales by day" },
  { value: "sales-by-category", label: "Sales by category" },
  { value: "order-lines", label: "Order lines (for GST filing)" },
];

export default function SellerReportsPage() {
  return (
    <>
      <PageHeader title="Reports" description="Your sales for any period up to a year. Download as CSV or Excel for your accountant." />
      <ReportViewer basePath="/seller/reports" reports={REPORTS} />
    </>
  );
}
