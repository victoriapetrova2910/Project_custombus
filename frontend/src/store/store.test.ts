import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../account/demoProfiles", () => ({
  readSession: vi.fn(() => null),
  readToken: vi.fn(() => "test-token"),
  writeSession: vi.fn(),
}));
vi.mock("../api/preorders", () => ({
  requestBookingApi: vi.fn(),
  getMyPreorders: vi.fn(),
  BookingApiError: class extends Error {
    status: number;
    constructor(message: string, status: number) {
      super(message);
      this.status = status;
    }
  },
}));

import { readSession, writeSession } from "../account/demoProfiles";
import { BookingApiError, getMyPreorders, requestBookingApi, type Preorder } from "../api/preorders";
import { createAppStore } from "./index";
import { profileChanged, restoreSession } from "./authSlice";
import { fetchBookings, updateBooking } from "./bookingsSlice";

const passenger = { id: 7, name: "Test passenger", role: "passenger" as const };
const another = { id: 8, name: "Another passenger", role: "passenger" as const };
const order: Preorder = {
  id: 21, user_id: passenger.id, trip_id: 30, departure_point: "A",
  destination_point: "B", departure_time: "2026-11-29T10:00:00+03:00",
  seats_count: 1, status: "pending", created_at: "2026-11-28T12:00:00+03:00",
  source: "server", total_price: 83,
};

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((complete) => { resolve = complete; });
  return { promise, resolve };
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(readSession).mockReturnValue(null);
  vi.mocked(requestBookingApi).mockResolvedValue({ ok: true });
  vi.mocked(getMyPreorders).mockResolvedValue([]);
});

describe("Общее состояние аккаунта и заказов", () => {
  it("обновляет профиль и очищает заказы при выходе", async () => {
    const store = createAppStore();
    store.dispatch(profileChanged(passenger));
    store.dispatch(updateBooking(order));
    expect(store.getState().bookings.items).toHaveLength(1);
    store.dispatch(profileChanged(null));
    expect(store.getState().auth.profile).toBeNull();
    expect(store.getState().bookings.items).toEqual([]);
    expect(writeSession).toHaveBeenLastCalledWith(null);
    expect(requestBookingApi).toHaveBeenCalledWith("/auth/logout", { method: "POST" });
  });

  it("восстанавливает сохранённый профиль с подтверждением сервера", async () => {
    vi.mocked(readSession).mockReturnValue(passenger);
    vi.mocked(requestBookingApi).mockResolvedValue(passenger);
    const store = createAppStore();
    await store.dispatch(restoreSession());
    expect(store.getState().auth.profile).toEqual(passenger);
    expect(store.getState().auth.status).toBe("authenticated");
    expect(writeSession).toHaveBeenLastCalledWith(passenger);
  });

  it("не восстанавливает аккаунт запоздавшим ответом после выхода", async () => {
    const response = deferred<typeof passenger>();
    vi.mocked(requestBookingApi).mockImplementationOnce(() => response.promise);
    const store = createAppStore();
    const loading = store.dispatch(restoreSession());
    store.dispatch(profileChanged(null));
    response.resolve(passenger);
    await loading;
    expect(store.getState().auth.profile).toBeNull();
    expect(store.getState().auth.status).toBe("anonymous");
  });

  it("сохраняет вход при сетевой ошибке и отзывает при ответе 401", async () => {
    const store = createAppStore();
    store.dispatch(profileChanged(passenger));
    vi.mocked(requestBookingApi).mockRejectedValueOnce(new Error("offline"));
    await store.dispatch(restoreSession());
    expect(store.getState().auth.profile).toEqual(passenger);
    vi.mocked(requestBookingApi).mockRejectedValueOnce(new BookingApiError("Expired", 401));
    await store.dispatch(restoreSession());
    expect(store.getState().auth.profile).toBeNull();
    expect(writeSession).toHaveBeenLastCalledWith(null);
  });

  it("не загружает заказы старого пользователя после смены аккаунта", async () => {
    const response = deferred<Preorder[]>();
    vi.mocked(getMyPreorders).mockReturnValueOnce(response.promise);
    const store = createAppStore();
    store.dispatch(profileChanged(passenger));
    const loading = store.dispatch(fetchBookings(passenger.id));
    store.dispatch(profileChanged(another));
    response.resolve([order]);
    await loading;
    expect(store.getState().auth.profile).toEqual(another);
    expect(store.getState().bookings.items).toEqual([]);
    expect(store.getState().bookings.ownerId).toBeNull();
  });

  it("объединяет одновременные запросы одной истории", async () => {
    const response = deferred<Preorder[]>();
    vi.mocked(getMyPreorders).mockReturnValueOnce(response.promise);
    const store = createAppStore();
    store.dispatch(profileChanged(passenger));
    const loading = store.dispatch(fetchBookings(passenger.id));
    await store.dispatch(fetchBookings(passenger.id));
    expect(getMyPreorders).toHaveBeenCalledTimes(1);
    response.resolve([order]);
    await loading;
    expect(store.getState().bookings.items).toEqual([order]);
  });

  it("не перезаписывает оплаченный билет старым ответом загрузки", async () => {
    const response = deferred<Preorder[]>();
    const store = createAppStore();
    store.dispatch(profileChanged(passenger));
    store.dispatch(updateBooking(order));
    vi.mocked(getMyPreorders).mockReturnValueOnce(response.promise);
    const loading = store.dispatch(fetchBookings(passenger.id));
    store.dispatch(updateBooking({ ...order, status: "confirmed", ticket_code: "POPUTI-TEST" }));
    response.resolve([order]);
    await loading;
    expect(store.getState().bookings.items[0].status).toBe("confirmed");
    expect(store.getState().bookings.items[0].ticket_code).toBe("POPUTI-TEST");
  });

  it("игнорирует результат изменения заказа после выхода или смены аккаунта", () => {
    const store = createAppStore();
    store.dispatch(profileChanged(passenger));
    store.dispatch(profileChanged(null));
    store.dispatch(updateBooking(order));
    expect(store.getState().bookings.items).toEqual([]);
    store.dispatch(profileChanged(another));
    store.dispatch(updateBooking(order));
    expect(store.getState().bookings.items).toEqual([]);
  });

  it("позволяет повторить загрузку после ошибки", async () => {
    const store = createAppStore();
    store.dispatch(profileChanged(passenger));
    vi.mocked(getMyPreorders).mockRejectedValueOnce(new Error("offline"));
    await store.dispatch(fetchBookings(passenger.id));
    expect(store.getState().bookings.status).toBe("failed");
    expect(store.getState().bookings.error).toBe("offline");
    vi.mocked(getMyPreorders).mockResolvedValueOnce([order]);
    await store.dispatch(fetchBookings(passenger.id));
    expect(store.getState().bookings.items).toEqual([order]);
    expect(store.getState().bookings.error).toBeNull();
  });
});
