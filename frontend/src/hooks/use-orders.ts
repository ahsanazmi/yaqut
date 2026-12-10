"use client";

import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api, ApiError } from "@/lib/api/client";
import { openRazorpay } from "@/lib/razorpay";
import { SITE } from "@/lib/site";
import type { CheckoutPayment, Order } from "@/lib/types";

/**
 * Opens Razorpay for an order and confirms the result with our API.
 * Returns the updated order, or null if the customer closed the window / it failed.
 */
export function usePayOrder() {
  const qc = useQueryClient();
  const [paying, setPaying] = useState(false);

  async function pay(orderId: string, payment?: CheckoutPayment): Promise<Order | null> {
    setPaying(true);
    try {
      const params = payment ?? (await api<CheckoutPayment>(`/account/orders/${orderId}/pay`, { method: "POST" }));
      const result = await openRazorpay(params, SITE.name);
      if (!result) {
        toast.info("Payment not completed. You can pay from your order page before it expires.");
        return null;
      }
      const order = await api<Order>(`/account/orders/${orderId}/payment/verify`, { method: "POST", body: result });
      qc.setQueryData(["order", orderId], order);
      qc.invalidateQueries({ queryKey: ["orders"] });
      if (order.payment_status === "paid") toast.success("Payment received. Thank you!");
      else if (order.payment_status === "refunded")
        toast.error("Sorry, an item sold out before your payment completed. A full refund has been issued.");
      return order;
    } catch (e) {
      toast.error(e instanceof ApiError || e instanceof Error ? e.message : "Payment could not be completed");
      return null;
    } finally {
      setPaying(false);
    }
  }

  return { pay, paying };
}
