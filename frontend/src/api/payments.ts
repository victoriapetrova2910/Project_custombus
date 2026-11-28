import { getPreorder, requestBookingApi } from "./preorders";

export async function processBookingPayment(preorderId: number, simulateFailure: boolean) {
  const payment = await requestBookingApi<{ id: number; status: string }>("/payments", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ preorder_id: preorderId }),
  });
  if (payment.status !== "paid") {
    await requestBookingApi("/payments/" + payment.id + (simulateFailure ? "/fail" : "/confirm"), {
      method: "POST",
    });
    if (simulateFailure) throw new Error("Сымитирован отказ банка. Заказ остался в ожидании оплаты.");
  }
  return getPreorder(preorderId);
}
