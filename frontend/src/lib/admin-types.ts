/** Response shapes of the /admin/* API (see backend app/modules/admin). Amounts are paise. */
import type { OrderHistory, OrderItem, ReturnRequest, Shipment } from "@/lib/types";

export type AdminDashboard = {
  gmv_30d_paise: number;
  orders_30d: number;
  aov_30d_paise: number;
  commission_30d_paise: number;
  new_customers_30d: number;
  daily_sales: { date: string; total_paise: number }[];
  top_sellers: { store_name: string; sales_paise: number }[];
  queues: Record<
    "seller_applications" | "products_to_review" | "orders_awaiting_acceptance" | "open_returns" | "manual_refunds" | "payouts_processing",
    number
  >;
};

export type AdminOrderRow = {
  id: string;
  order_number: string;
  customer_name: string | null;
  contact_email: string;
  status: string;
  payment_method: string;
  payment_status: string;
  total_paise: number;
  refunded_paise: number;
  store_count: number;
  item_count: number;
  created_at: string;
};

export type AdminRefund = {
  id: string;
  order_id: string;
  order_number: string | null;
  payment_method: string | null;
  seller_order_id: string | null;
  amount_paise: number;
  reason: string;
  status: string;
  provider_refund_id: string | null;
  failure_reason: string | null;
  manual: boolean;
  created_at: string;
  processed_at: string | null;
};

export type AdminSellerOrder = {
  id: string;
  seller_id: string;
  sub_order_number: string;
  status: string;
  store_name: string;
  store_slug: string;
  subtotal_paise: number;
  discount_paise: number;
  shipping_paise: number;
  total_paise: number;
  commission_paise: number;
  tcs_paise: number;
  tds_paise: number;
  seller_net_paise: number;
  refunded_paise: number;
  cancel_reason: string | null;
  can_cancel: boolean;
  can_deliver: boolean;
  items: OrderItem[];
  shipments: Shipment[];
  returns: ReturnRequest[];
};

export type AdminOrder = {
  id: string;
  order_number: string;
  status: string;
  payment_method: string;
  payment_status: string;
  subtotal_paise: number;
  discount_paise: number;
  shipping_paise: number;
  tax_paise: number;
  total_paise: number;
  refunded_paise: number;
  coupon_code: string | null;
  shipping_address: Record<string, string | null>;
  customer_note: string | null;
  created_at: string;
  placed_at: string | null;
  cancel_reason: string | null;
  customer: { id: string; full_name: string | null; email: string; phone: string | null };
  seller_orders: AdminSellerOrder[];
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
  history: OrderHistory[];
};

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

export type CommissionRule = {
  id: string;
  scope: "category" | "seller";
  category_id: number | null;
  seller_id: string | null;
  target_name: string | null;
  rate_bps: number;
  effective_from: string | null;
  effective_to: string | null;
  note: string | null;
};

export type SellerBalance = {
  seller_id: string;
  store_name: string;
  legal_name: string;
  pending_paise: number;
  available_paise: number;
  lifetime_earned_paise: number;
  lifetime_paid_paise: number;
};

export type Payout = {
  id: string;
  payout_number: string;
  seller_id: string;
  store_name: string | null;
  amount_paise: number;
  status: string;
  method: string;
  account: Record<string, string | null> | null;
  utr: string | null;
  note: string | null;
  created_at: string;
  paid_at: string | null;
};

export type FinanceSummary = {
  sellers_pending_paise: number;
  sellers_available_paise: number;
  paid_out_paise: number;
  payouts_processing_paise: number;
  manual_refunds_pending: number;
};

export type Coupon = {
  id: string;
  code: string;
  description: string | null;
  owner_type: "platform" | "seller";
  seller_id: string | null;
  store_name: string | null;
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
