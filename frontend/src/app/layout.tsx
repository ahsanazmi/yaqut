import type { Metadata } from "next";
import { Amiri, Italiana, Jost, Noto_Nastaliq_Urdu } from "next/font/google";
import { Providers } from "@/components/providers";
import "./globals.css";

const display = Italiana({ variable: "--font-display", subsets: ["latin"], weight: "400" });
const body = Jost({ variable: "--font-body", subsets: ["latin"] });
const arabic = Amiri({ variable: "--font-arabic", subsets: ["arabic"], weight: ["400", "700"] });
const urdu = Noto_Nastaliq_Urdu({ variable: "--font-urdu", subsets: ["arabic"], weight: ["400"] });

const SITE_URL = process.env.NEXT_PUBLIC_SITE_URL ?? "http://localhost:3000";

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: {
    default: "Qalam: Calligraphy & Islamic Wall Art Marketplace",
    template: "%s · Qalam",
  },
  description:
    "Handmade Arabic, Urdu, Islamic and Quranic calligraphy from independent artists. Wall art, boards, frames and custom commissions.",
  openGraph: { type: "website", siteName: "Qalam" },
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      className={`${display.variable} ${body.variable} ${arabic.variable} ${urdu.variable} h-full antialiased`}
    >
      <body className="min-h-full flex flex-col bg-background text-foreground">
        <Providers>{children}</Providers>
      </body>
    </html>
  );
}
