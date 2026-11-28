import type { LineString } from "geojson";
import { normalizeOrder, requestBookingApi, type Preorder } from "./preorders";

export type RideRequest = {
  origin: { stop_id?: number; label: string; latitude: number; longitude: number };
  destination: { stop_id?: number; label: string; latitude: number; longitude: number };
  mode: "now" | "scheduled";
  time_mode: "departure" | "arrival";
  departure_time?: string;
  seats_count: number;
};
export type RideQuote = {
  shared: boolean;
  vehicle: string;
  departure_time: string;
  arrival_time: string;
  ride_minutes: number;
  available_seats: number;
  geometry?: LineString;
  stops: { name: string; latitude: number; longitude: number; time: string }[];
};

export function quoteRide(request: RideRequest, signal: AbortSignal) {
  return requestBookingApi<RideQuote>("/rides/quote", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(request), signal,
  });
}

export function bookRide(request: RideRequest, bookingKey: string) {
  return requestBookingApi<Preorder>("/rides", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...request, booking_key: bookingKey }),
  }).then(normalizeOrder);
}
