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
    default: "YAQUT: Arabic, Urdu & Quranic Calligraphy",
    template: "%s · YAQUT",
  },
  description:
    "Arabic, Islamic, Urdu and Quranic calligraphy from YAQUT, Aligarh: wall art, wooden and canvas pieces, and personalised calligraphy gifts.",
  openGraph: { type: "website", siteName: "YAQUT" },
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
