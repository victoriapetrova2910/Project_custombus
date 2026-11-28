import { readToken } from "../account/demoProfiles";
export type PreorderStatus = "pending" | "confirmed" | "cancelled" | "completed";

export type PreorderCreate = {
  user_id: number;
  trip_id: number;
  from_stop_id?: number;
  to_stop_id?: number;
  seats_count: number;
  // Дополнительные параметры для сохранения контекста маршрута
  departure_point?: string;
  destination_point?: string;
  departure_time?: string;
  price_per_seat?: number;
};

export type Preorder = {
  id: number;
  user_id: number;
  trip_id: number | null;
  departure_point: string;
  destination_point: string;
  departure_time: string;
  seats_count: number;
  status: PreorderStatus;
  created_at: string;
  price_per_seat?: number;
  total_price?: number;
  paid_at?: string;
  cancelled_at?: string;
  source?: "server";
  refund_amount?: number;
  trip_status?: string;
  arrival_time?: string;
  ticket_code?: string;
  cancellation_reason?: string;
  demo_ticket_code?: string;
  demo_boarded_at?: string;
  boarded_at?: string;
  no_show_at?: string;
};

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000";

export class BookingApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

export async function requestBookingApi<T>(path: string, options?: RequestInit): Promise<T> {
  const headers = new Headers(options?.headers);
  const token = readToken();
  if (token) headers.set("Authorization", "Bearer " + token);
  const response = await fetch(API_BASE_URL + "/api/v1" + path, { ...options, headers });
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new BookingApiError(typeof data?.detail === "string" ? data.detail : "Сервер вернул ошибку " + response.status, response.status);
  }
  return response.json() as Promise<T>;
}

export function normalizeOrder(order: Preorder): Preorder {
  const moscowTime = (value: string) => value.endsWith("Z") || value.slice(-6).includes("+") || value.slice(-6).includes("-")
    ? value : value + "+03:00";
  return {
    ...order, source: "server",
    departure_time: moscowTime(order.departure_time),
    arrival_time: order.arrival_time ? moscowTime(order.arrival_time) : undefined,
    created_at: moscowTime(order.created_at),
    paid_at: order.paid_at ? moscowTime(order.paid_at) : undefined,
    cancelled_at: order.cancelled_at ? moscowTime(order.cancelled_at) : undefined,
    boarded_at: order.boarded_at ? moscowTime(order.boarded_at) : undefined,
    no_show_at: order.no_show_at ? moscowTime(order.no_show_at) : undefined,
    price_per_seat: Number(order.price_per_seat),
    total_price: Number(order.total_price),
    refund_amount: order.refund_amount == null ? undefined : Number(order.refund_amount),
  };
}

export async function createPreorder({ user_id, trip_id, seats_count, from_stop_id, to_stop_id }: PreorderCreate) {
  return normalizeOrder(await requestBookingApi<Preorder>("/preorders", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ user_id, trip_id, seats_count, from_stop_id, to_stop_id }),
  }));
}

export async function getPreorder(id: number) {
  return normalizeOrder(await requestBookingApi<Preorder>("/preorders/" + id));
}

export async function cancelPreorder(id: number, reason = "") {
  return normalizeOrder(await requestBookingApi<Preorder>("/preorders/" + id + "/cancel", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ reason }) }));
}

export async function getMyPreorders(userId: number, signal?: AbortSignal) {
  return (await requestBookingApi<Preorder[]>("/my/preorders?user_id=" + userId, { signal })).map(normalizeOrder);
}
