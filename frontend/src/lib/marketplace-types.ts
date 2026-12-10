/** Shapes of the /seller/marketplaces and /admin/marketplaces API. Amounts are paise. */

export type MarketplaceInfo = {
  code: string;
  name: string;
  environment: "sandbox" | "live";
  is_enabled: boolean;
  has_adapter: boolean;
  capabilities: string[];
  credential_fields: { key: string; label: string; secret: boolean; help: string }[];
  description: string;
  requirements: string;
  docs_url: string | null;
  blockers: string[];
  account_count?: number;
  live_listings?: number;
};

export type AccountSettings = { buffer_qty: number; price_markup_bps: number; untracked_qty: number; auto_import: boolean };

export type MarketplaceAccount = {
  id: string;
  seller_id: string;
  store_name: string | null;
  marketplace_code: string;
  marketplace_name: string;
  environment: string | null;
  display_name: string;
  external_account_id: string | null;
  status: string;
  credentials_hint: string | null;
  settings: AccountSettings;
  last_verified_at: string | null;
  last_order_sync_at: string | null;
  last_error: string | null;
  created_at: string;
};

export type Listing = {
  id: string;
  account_id: string;
  product_id: string;
  variant_id: string;
  product_title: string | null;
  variant_title: string | null;
  external_sku: string;
  external_listing_id: string | null;
  status: string;
  price_override_paise: number | null;
  attributes: Record<string, string>;
  validation_errors: string[];
  last_synced_qty: number | null;
  last_synced_price_paise: number | null;
  last_synced_at: string | null;
  last_error: string | null;
  updated_at: string;
};

export type MarketplaceOrder = {
  id: string;
  account_id: string;
  account_name: string | null;
  marketplace_code: string;
  external_order_id: string;
  status: string;
  buyer_name: string | null;
  ship_city: string | null;
  ship_state: string | null;
  total_paise: number;
  currency: string;
  placed_at: string | null;
  conflict_reason: string | null;
  resolution_note: string | null;
  carrier: string | null;
  tracking_number: string | null;
  created_at: string;
  items: { id: string; external_sku: string; title: string; quantity: number; unit_price_paise: number; status: string; variant_id: string | null }[];
};

export type SyncJob = {
  id: string;
  account_id: string;
  account_name: string | null;
  listing_id: string | null;
  marketplace_order_id: string | null;
  job_type: string;
  status: string;
  attempts: number;
  max_attempts: number;
  next_attempt_at: string;
  last_error: string | null;
  error_kind: string | null;
  created_at: string;
  finished_at: string | null;
};

export type SyncLog = {
  id: number;
  job_id: string;
  operation: string;
  ok: boolean;
  status_code: number | null;
  request: Record<string, unknown>;
  response: Record<string, unknown>;
  error: string | null;
  duration_ms: number;
  created_at: string;
};

export const JOB_LABEL: Record<string, string> = {
  verify: "Verify credentials",
  publish: "Publish listing",
  inventory: "Push stock",
  price: "Push price",
  delist: "Delist",
  import_orders: "Import orders",
  ack_order: "Acknowledge order",
  ship_order: "Confirm shipment",
  cancel_order: "Cancel order",
};

export const CAPABILITY_LABEL: Record<string, string> = {
  listings: "Listings",
  inventory_push: "Stock sync",
  price_push: "Price sync",
  order_pull: "Order import",
  order_webhooks: "Order webhooks",
  ship_confirm: "Shipment confirmation",
  cancel: "Cancellation",
};
