/** Reviews, messaging and notification shapes. */

export type Review = {
  id: string;
  product_id: string;
  product_title: string | null;
  product_slug: string | null;
  rating: number;
  title: string | null;
  body: string;
  author: string | null;
  verified_purchase: boolean;
  status: "published" | "hidden";
  moderation_note: string | null;
  seller_reply: string | null;
  seller_replied_at: string | null;
  helpful_count: number;
  report_count: number;
  images: { id: string; url: string }[];
  created_at: string;
  updated_at: string;
  open_reports?: number;
  store_name?: string | null;
  reports?: { id: string; reason: string; details: string | null; status: string; reporter_email: string; created_at: string }[];
};

export type RatingSummary = { average: number; count: number; distribution: Record<string, number>; awaiting_reply?: number };

export type EligibleItem = {
  order_item_id: string;
  product_id: string;
  product_title: string;
  product_slug: string;
  variant_title: string | null;
  image_url: string | null;
  order_number: string;
  delivered_at: string | null;
};

export const REPORT_REASONS: Record<string, string> = {
  spam: "Spam or advertising",
  offensive: "Offensive or abusive",
  not_about_product: "Not about the product",
  personal_info: "Shares personal information",
  fake: "Seems fake",
  other: "Something else",
};

export type Conversation = {
  id: string;
  subject: string;
  status: string;
  store: { name: string; slug: string; logo_url: string | null } | null;
  customer_name: string;
  product: { id: string; title: string; slug: string } | null;
  sub_order_number: string | null;
  unread: number;
  last_message_at: string;
  last_message_preview: string;
  created_at: string;
};

export type ChatMessage = { id: string; sender_role: "customer" | "seller" | "admin"; body: string; redacted: boolean; created_at: string };
export type Thread = Conversation & { messages: ChatMessage[] };

export type AppNotification = { id: string; type: string; title: string; body: string; link: string | null; read: boolean; created_at: string };
