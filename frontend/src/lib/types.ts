/** API response types (mirrors the FastAPI Pydantic schemas). */

import type { CartLine } from "@/hooks/use-cart";

export type Paged<T> = { items: T[]; total: number; page: number; page_size: number };

export type Category = {
  id: number;
  parent_id: number | null;
  slug: string;
  name: string;
  description: string | null;
  image_url: string | null;
  sort_order: number;
  is_active: boolean;
  product_count: number | null;
};

export type ProductImage = { id: string; url: string; alt_text: string | null; width: number | null; height: number | null; sort_order: number };

export type Variant = {
  id: string;
  sku: string;
  title: string;
  option1: string | null;
  option2: string | null;
  option3: string | null;
  price_paise: number;
  compare_at_price_paise: number | null;
  weight_grams: number | null;
  length_mm: number | null;
  width_mm: number | null;
  height_mm: number | null;
  is_active: boolean;
  tracking_mode: "tracked" | "made_to_order" | "unlimited";
  stock: number | null;
  reserved: number | null;
  available: number | null;
  low_stock_threshold: number | null;
};

export type CustomField = {
  id?: string;
  label: string;
  field_type: "text" | "textarea" | "select" | "dimensions";
  required: boolean;
  max_length: number | null;
  choices: string[];
  price_delta_paise: number;
  help_text: string | null;
  rtl: boolean;
};

export type StoreBrief = { id: string; slug: string; name: string; city: string | null; logo_url: string | null; rating_avg: number; rating_count: number };

export type Product = {
  id: string;
  slug: string;
  title: string;
  subtitle: string | null;
  description: string;
  status: string;
  moderation_note: string | null;
  product_type: "physical" | "made_to_order" | "digital";
  category: Category;
  script_style: string | null;
  language: string | null;
  materials: string | null;
  hsn_code: string | null;
  tax_rate_bps: number;
  lead_time_days: number;
  is_returnable: boolean;
  is_featured: boolean;
  tags: string[];
  options: { name: string; values: string[] }[];
  images: ProductImage[];
  variants: Variant[];
  custom_fields: CustomField[];
  min_price_paise: number;
  rating_avg: number;
  rating_count: number;
  sales_count: number;
  published_at: string | null;
  created_at: string;
  updated_at: string;
  store: StoreBrief | null;
};

export type ProductCard = {
  id: string;
  slug: string;
  title: string;
  subtitle: string | null;
  image_url: string | null;
  image_alt: string | null;
  price_paise: number;
  compare_at_price_paise: number | null;
  rating_avg: number;
  rating_count: number;
  status: string;
  store_name: string | null;
  store_slug: string | null;
  in_stock: boolean;
  is_customizable: boolean;
  stock_total: number | null;
  created_at: string;
};

export type Store = {
  id: string;
  slug: string;
  name: string;
  tagline: string | null;
  description: string | null;
  city: string | null;
  logo_url: string | null;
  banner_url: string | null;
  policies: { returns?: string; shipping?: string };
  rating_avg: number;
  rating_count: number;
};

export type SellerDocument = {
  id: string;
  doc_type: string;
  status: string;
  original_name: string | null;
  content_type: string;
  review_note: string | null;
  created_at: string;
};

export type SellerApplication = {
  id: string;
  user_id: string;
  status: "draft" | "submitted" | "approved" | "rejected" | "suspended";
  legal_name: string;
  business_type: string;
  contact_phone: string;
  pan_last4: string | null;
  gstin: string | null;
  address: { line1?: string; line2?: string; city?: string; state?: string; postal_code?: string };
  rejection_reason: string | null;
  commission_rate_bps: number | null;
  submitted_at: string | null;
  approved_at: string | null;
  created_at: string;
  store: Store | null;
  documents: SellerDocument[];
  payout_account: { account_holder: string; account_last4: string; ifsc: string; bank_name: string | null; upi_id: string | null; verified: boolean } | null;
  missing_requirements: string[];
};

export type Address = {
  id: string;
  label: string | null;
  full_name: string;
  phone: string;
  line1: string;
  line2: string | null;
  landmark: string | null;
  city: string;
  state: string;
  postal_code: string;
  country: string;
  is_default_shipping: boolean;
};

export const INDIAN_STATES = [
  "Andaman and Nicobar Islands", "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chandigarh", "Chhattisgarh",
  "Dadra and Nagar Haveli and Daman and Diu", "Delhi", "Goa", "Gujarat", "Haryana", "Himachal Pradesh", "Jammu and Kashmir",
  "Jharkhand", "Karnataka", "Kerala", "Ladakh", "Lakshadweep", "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya",
  "Mizoram", "Nagaland", "Odisha", "Puducherry", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana", "Tripura",
  "Uttar Pradesh", "Uttarakhand", "West Bengal",
];

// ---------------------------------------------------------------- checkout & orders


export type QuoteGroup = {
  seller_id: string;
  store_name: string;
  store_slug: string;
  items: (CartLine & { discount_paise: number })[];
  subtotal_paise: number;
  discount_paise: number;
  shipping_paise: number;
  total_paise: number;
};

export type Quote = {
  groups: QuoteGroup[];
  subtotal_paise: number;
  discount_paise: number;
  shipping_paise: number;
  tax_paise: number;
  total_paise: number;
  coupon_code: string | null;
  coupon_error: string | null;
  cod_available: boolean;
  cod_reason: string | null;
  online_payment_available: boolean;
  issues: string[];
};

export type CheckoutPayment = {
  key_id: string;
  provider_order_id: string;
  amount_paise: number;
  currency: string;
  order_id: string;
  order_number: string;
  expires_at: string | null;
  prefill: { name?: string; email?: string; contact?: string | null };
};

export type OrderItem = {
  id: string;
  product_id: string | null;
  product_slug: string;
  product_title: string;
  variant_title: string | null;
  sku: string;
  image_url: string | null;
  unit_price_paise: number;
  quantity: number;
  line_total_paise: number;
  discount_paise: number;
  tax_paise: number;
  customization: { field_id: string; label: string; value: string; rtl: boolean }[];
  status: string;
  returnable_quantity: number;
};

export type Shipment = {
  id: string;
  direction: string;
  provider: string;
  carrier: string;
  tracking_number: string;
  tracking_url: string | null;
  status: string;
  shipped_at: string | null;
  delivered_at: string | null;
  events: { at: string; status: string; note: string | null }[];
};

export type ReturnRequest = {
  id: string;
  order_id: string;
  seller_order_id: string;
  order_item_id: string;
  quantity: number;
  reason: string;
  details: string | null;
  status: string;
  refund_amount_paise: number;
  seller_note: string | null;
  restock: boolean | null;
  created_at: string;
  decided_at: string | null;
  received_at: string | null;
  product_title: string | null;
  image_url: string | null;
  order_number: string | null;
  sub_order_number: string | null;
};

export const RETURN_REASONS: Record<string, string> = {
  damaged: "Arrived damaged",
  wrong_item: "Wrong item sent",
  not_as_described: "Not as described",
  quality: "Quality issue",
  changed_mind: "Changed my mind",
  other: "Other",
};

export type SellerOrder = {
  id: string;
  sub_order_number: string;
  status: string;
  store_name: string;
  store_slug: string;
  subtotal_paise: number;
  discount_paise: number;
  shipping_paise: number;
  total_paise: number;
  refunded_paise: number;
  accepted_at: string | null;
  shipped_at: string | null;
  delivered_at: string | null;
  cancelled_at: string | null;
  cancel_reason: string | null;
  can_cancel: boolean;
  return_deadline: string | null;
  items: OrderItem[];
  shipments: Shipment[];
  returns: ReturnRequest[];
};

export type OrderHistory = {
  to_status: string;
  from_status: string | null;
  seller_order_id: string | null;
  actor_role: string | null;
  note: string | null;
  created_at: string;
};

export type Order = {
  id: string;
  order_number: string;
  status: string;
  payment_method: "razorpay" | "cod";
  payment_status: string;
  subtotal_paise: number;
  discount_paise: number;
  shipping_paise: number;
  tax_paise: number;
  total_paise: number;
  refunded_paise: number;
  coupon_code: string | null;
  shipping_address: Record<string, string | null>;
  contact_email: string;
  contact_phone: string | null;
  customer_note: string | null;
  payment_expires_at: string | null;
  created_at: string;
  placed_at: string | null;
  cancelled_at: string | null;
  cancel_reason: string | null;
  can_pay: boolean;
  can_cancel: boolean;
  seller_orders: SellerOrder[];
  history: OrderHistory[];
};

export type OrderSummary = {
  id: string;
  order_number: string;
  status: string;
  payment_method: string;
  payment_status: string;
  total_paise: number;
  item_count: number;
  first_item_title: string | null;
  first_item_image: string | null;
  store_count: number;
  created_at: string;
  placed_at: string | null;
};

export type PlaceOrderResponse = { order: Order; payment?: CheckoutPayment; payment_error?: string };

// ---------------------------------------------------------------- seller centre

export type SellerOrderSummary = {
  id: string;
  sub_order_number: string;
  order_number: string;
  status: string;
  payment_method: string;
  customer_name: string;
  city: string | null;
  item_count: number;
  first_item_title: string | null;
  first_item_image: string | null;
  total_paise: number;
  seller_net_paise: number;
  created_at: string;
  placed_at: string | null;
  open_returns: number;
};

export type SellerOrderDetail = {
  id: string;
  sub_order_number: string;
  order_number: string;
  status: string;
  payment_method: string;
  payment_status: string;
  shipping_address: Record<string, string | null>;
  customer_note: string | null;
  subtotal_paise: number;
  discount_paise: number;
  seller_discount_paise: number;
  shipping_paise: number;
  tax_paise: number;
  total_paise: number;
  commission_rate_bps: number;
  commission_paise: number;
  tcs_paise: number;
  tds_paise: number;
  seller_net_paise: number;
  refunded_paise: number;
  seller_note: string | null;
  cancel_reason: string | null;
  placed_at: string | null;
  accepted_at: string | null;
  shipped_at: string | null;
  delivered_at: string | null;
  cancelled_at: string | null;
  allowed_actions: ("accept" | "reject" | "ready" | "ship" | "deliver" | "cancel")[];
  items: OrderItem[];
  shipments: Shipment[];
  returns: ReturnRequest[];
  history: OrderHistory[];
};

export type WalletBalances = {
  pending_paise: number;
  available_paise: number;
  lifetime_earned_paise: number;
  lifetime_paid_paise: number;
};

export type SellerDashboard = {
  to_accept: number;
  to_ship: number;
  in_transit: number;
  open_returns: number;
  low_stock: number;
  sales_30d_paise: number;
  orders_30d: number;
  daily_sales: { date: string; total_paise: number }[];
  wallet: WalletBalances;
};

export type WalletTx = {
  id: number;
  type: string;
  bucket: "pending" | "available";
  amount_paise: number;
  balance_after_paise: number;
  description: string | null;
  seller_order_id: string | null;
  sub_order_number: string | null;
  created_at: string;
};
