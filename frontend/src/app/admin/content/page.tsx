"use client";

import { useState } from "react";
import { BannersSection } from "@/components/admin/content/banners";
import { FaqsSection } from "@/components/admin/content/faqs";
import { PagesSection } from "@/components/admin/content/pages";
import { FilterTabs, PageHeader } from "@/components/dashboard/ui";

type Tab = "banners" | "pages" | "faqs";

export default function AdminContentPage() {
  const [tab, setTab] = useState<Tab>("banners");
  return (
    <>
      <PageHeader title="Website content" description="Homepage banners, information pages and FAQs. Changes appear on the storefront within a few minutes." />
      <div className="mb-5">
        <FilterTabs value={tab} onChange={(v) => setTab((v || "banners") as Tab)} options={[{ value: "banners", label: "Banners" }, { value: "pages", label: "Pages" }, { value: "faqs", label: "FAQs" }]} />
      </div>
      {tab === "banners" && <BannersSection />}
      {tab === "pages" && <PagesSection />}
      {tab === "faqs" && <FaqsSection />}
    </>
  );
}
