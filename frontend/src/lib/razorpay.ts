/**
 * Razorpay Checkout loader. The browser only ever receives the public key id and the
 * Razorpay order id from our API; the payment is confirmed server-side afterwards.
 */
import type { CheckoutPayment } from "@/lib/types";

const SRC = "https://checkout.razorpay.com/v1/checkout.js";

export type RazorpaySuccess = {
  razorpay_order_id: string;
  razorpay_payment_id: string;
  razorpay_signature: string;
};

type RazorpayInstance = { open: () => void; on: (event: string, cb: (resp: unknown) => void) => void };
type RazorpayCtor = new (options: Record<string, unknown>) => RazorpayInstance;

let loading: Promise<RazorpayCtor> | null = null;

function loadScript(): Promise<RazorpayCtor> {
  const w = window as unknown as { Razorpay?: RazorpayCtor };
  if (w.Razorpay) return Promise.resolve(w.Razorpay);
  loading ??= new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = SRC;
    s.async = true;
    s.onload = () => (w.Razorpay ? resolve(w.Razorpay) : reject(new Error("Razorpay failed to load")));
    s.onerror = () => {
      loading = null;
      reject(new Error("Could not load the payment window. Check your connection and try again."));
    };
    document.body.appendChild(s);
  });
  return loading;
}

/** Opens Razorpay Checkout. Resolves with the signed result, or null if the customer closed it. */
export async function openRazorpay(payment: CheckoutPayment, brand: string): Promise<RazorpaySuccess | null> {
  const Razorpay = await loadScript();
  return new Promise((resolve) => {
    const rzp = new Razorpay({
      key: payment.key_id,
      order_id: payment.provider_order_id,
      amount: payment.amount_paise,
      currency: payment.currency,
      name: brand,
      description: `Order ${payment.order_number}`,
      prefill: payment.prefill,
      theme: { color: "#0f4c3a" },
      handler: (resp: RazorpaySuccess) => resolve(resp),
      modal: { ondismiss: () => resolve(null), confirm_close: true },
    });
    rzp.open();
  });
}
