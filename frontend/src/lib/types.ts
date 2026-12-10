/** API response types (mirrors the FastAPI Pydantic schemas). */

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
