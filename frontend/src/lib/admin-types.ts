/** Response shapes of the /admin/* API (see backend app/modules/admin). Amounts are paise. */
import type { Order } from "@/lib/types";

export type AdminDashboard = {
  gross_sales_30d_paise: number;
  refunds_30d_paise: number;
  net_sales_30d_paise: number;
  orders_30d: number;
  aov_30d_paise: number;
  delivered_30d: number;
  cancelled_30d: number;
  new_customers_30d: number;
  stock_retail_value_paise: number;
  daily_sales: { date: string; total_paise: number }[];
  best_sellers: { product_title: string; units: number }[];
  recent_orders: { id: string; order_number: string; status: string; total_paise: number; placed_at: string | null }[];
  queues: Record<"to_process" | "to_dispatch" | "in_transit" | "open_returns" | "manual_refunds" | "low_stock" | "out_of_stock", number>;
};

export type AdminOrderRow = {
  id: string;
  order_number: string;
  customer_name: string | null;
  contact_email: string;
  city: string | null;
  status: string;
  payment_method: string;
  payment_status: string;
  total_paise: number;
  refunded_paise: number;
  item_count: number;
  open_returns: number;
  created_at: string;
  placed_at: string | null;
};

export type AdminRefund = {
  id: string;
  order_id: string;
  order_number: string | null;
  payment_method: string | null;
  amount_paise: number;
  reason: string;
  status: string;
  provider_refund_id: string | null;
  failure_reason: string | null;
  manual: boolean;
  created_at: string;
  processed_at: string | null;
};

export type OrderAction = "start" | "pack" | "ready" | "ship" | "out_for_delivery" | "deliver" | "cancel";

export type AdminOrder = Order & {
  internal_note: string | null;
  allowed_actions: OrderAction[];
  customer: { id: string; full_name: string | null; email: string; phone: string | null };
  payments: {
    id: string;
    provider_order_id: string | null;
    provider_payment_id: string | null;
    amount_paise: number;
    status: string;
    method: string | null;
    refunded_paise: number;
    failure_reason: string | null;
    captured_at: string | null;
    created_at: string;
  }[];
  refunds: AdminRefund[];
};

export type OrderQueueCounts = Record<string, number>;

export type UserBrief = {
  id: string;
  email: string;
  full_name: string | null;
  phone: string | null;
  status: string;
  suspended_reason: string | null;
  roles: string[];
  email_verified: boolean;
  created_at: string;
  last_login_at: string | null;
};

export type CustomerRow = UserBrief & { order_count: number; total_spend_paise: number };
export type CustomerDetail = CustomerRow & {
  orders: { id: string; order_number: string; status: string; payment_status: string; total_paise: number; created_at: string }[];
};

export type Role = { code: string; name: string; permissions: string[] };

type FinanceWindow = { gross_sales_paise: number; refunds_paise: number; net_sales_paise: number; orders: number };

export type FinanceSummary = {
  last_30_days: FinanceWindow;
  all_time: FinanceWindow;
  cod_to_collect_paise: number;
  manual_refunds_pending: number;
  failed_refunds: number;
};

export type Coupon = {
  id: string;
  code: string;
  description: string | null;
  discount_type: "percent" | "fixed";
  value: number;
  max_discount_paise: number | null;
  min_order_paise: number;
  category_ids: number[] | null;
  usage_limit: number | null;
  per_user_limit: number;
  starts_at: string | null;
  ends_at: string | null;
  is_active: boolean;
  times_used: number;
  created_at: string;
};

export type Banner = {
  id: string;
  placement: "home_hero" | "home_strip";
  title: string;
  subtitle: string | null;
  image_url: string | null;
  link_url: string | null;
  cta_label: string | null;
  sort_order: number;
  is_active: boolean;
  starts_at: string | null;
  ends_at: string | null;
};

export type CmsPage = {
  id: string;
  slug: string;
  title: string;
  seo_description: string | null;
  is_published: boolean;
  updated_at: string;
  body_html?: string;
};

export type Faq = { id: string; category: string; question: string; answer: string; sort_order: number; is_published: boolean };

export type AuditEntry = {
  id: number;
  created_at: string;
  actor_email: string | null;
  actor_name: string | null;
  actor_roles: string[] | null;
  action: string;
  entity_type: string;
  entity_id: string | null;
  before: unknown;
  after: unknown;
  ip: string | null;
  request_id: string | null;
};

export type SettingsMap = Record<string, Record<string, unknown>>;
