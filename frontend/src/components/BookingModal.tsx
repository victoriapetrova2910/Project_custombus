import { useAppDispatch } from "../store/hooks";
import { updateBooking } from "../store/bookingsSlice";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { createPreorder, type Preorder } from "../api/preorders";
import { bookRide, type RideRequest } from "../api/rides";
import PaymentForm from "./PaymentForm";
import QrTicket from "./QrTicket";

export type BookingRideData = {
  tripId: number;
  request?: RideRequest;
  segment?: { fromStopId: number; toStopId: number };
  from: string;
  to: string;
  departureTime?: string;
  pickupMinutes: number;
  pricePerSeat: number;
  availableSeats: number;
  passengers: number;
  mode: "now" | "scheduled";
};

type BookingModalProps = {
  ride: BookingRideData;
  userId: number;
  onClose: () => void;
};

type Step = "details" | "payment" | "success";

export default function BookingModal({ ride, userId, onClose }: BookingModalProps) {
  const navigate = useNavigate();
  const dispatch = useAppDispatch();
  const [bookingKey] = useState(() => crypto.randomUUID());
  const [step, setStep] = useState<Step>("details");
  const [passengers, setPassengers] = useState(ride.passengers || 1);
  const [preorder, setPreorder] = useState<Preorder | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const total = ride.pricePerSeat * passengers;

  async function proceedToPayment() {
    if (busy) return;
    setError("");

    if (!Number.isInteger(passengers) || passengers < 1 || passengers > ride.availableSeats) {
      setError("Укажите количество пассажиров в пределах доступных мест.");
      return;
    }

    setBusy(true);
    try {
      const order = ride.segment ? await createPreorder({
        user_id: userId, trip_id: ride.tripId, seats_count: passengers,
        from_stop_id: ride.segment.fromStopId, to_stop_id: ride.segment.toStopId,
      }) : ride.request ? await bookRide({ ...ride.request, seats_count: passengers }, bookingKey)
        : await Promise.reject(new Error("Выберите точки поездки на карте или рейс из результатов поиска."));

      dispatch(updateBooking(order));
      setPreorder(order);
      setStep("payment");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Не удалось оформить заказ.");
    } finally {
      setBusy(false);
    }
  }

  function paymentSucceeded(order: Preorder) {
    if (order.source === "server") dispatch(updateBooking(order));
    setPreorder(order);
    setStep("success");
  }

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div
        className="modal-dialog"
        role="dialog"
        aria-modal="true"
        aria-label="Бронирование поездки"
        onClick={(event) => event.stopPropagation()}
        onKeyDown={(event) => {
          if (event.key === "Escape") onClose();
        }}
      >
        <button
          type="button"
          className="modal-close-btn"
          aria-label="Закрыть окно"
          onClick={onClose}
        >
          ×
        </button>

        {step === "details" && (
          <div className="booking-modal-body">
            <div className="modal-header">
              <span className="eyebrow">Бронирование</span>
              <h2>Подтверждение заказа</h2>
            </div>

            <div className="ride-summary-card">
              <div className="ride-summary__point">
                <span className="route-dot route-dot--start" />
                <div>
                  <small>Откуда</small>
                  <strong>{ride.from}</strong>
                </div>
              </div>

              <div className="ride-summary__point">
                <span className="route-dot route-dot--finish" />
                <div>
                  <small>Куда</small>
                  <strong>{ride.to}</strong>
                </div>
              </div>

              {ride.departureTime && (
                <div className="ride-summary__extra">
                  <span>
                    Отправление:{" "}
                    <strong>
                      {new Date(ride.departureTime).toLocaleString("ru-RU", {
                        day: "numeric",
                        month: "long",
                        hour: "2-digit",
                        minute: "2-digit",
                      })}
                    </strong>
                  </span>
                </div>
              )}
            </div>

            <div className="passengers-counter-block">
              <label>Количество пассажиров</label>
              <div className="counter-controls">
                <button
                  type="button"
                  className="counter-btn"
                  aria-label="Уменьшить число пассажиров"
                  disabled={passengers <= 1}
                  onClick={() => setPassengers((count) => Math.max(1, count - 1))}
                >
                  −
                </button>

                <span className="counter-value">{passengers}</span>

                <button
                  type="button"
                  className="counter-btn"
                  aria-label="Увеличить число пассажиров"
                  disabled={passengers >= ride.availableSeats}
                  onClick={() => setPassengers((count) => Math.min(ride.availableSeats, count + 1))}
                >
                  +
                </button>
              </div>

              <small className="counter-hint">
                Доступно мест: {ride.availableSeats}
              </small>
            </div>

            <div className="price-calculation-row">
              <div>
                <span>Тариф за место</span>
                <strong>{ride.pricePerSeat} ₽</strong>
              </div>

              <div className="price-calculation-row__total">
                <span>Итого</span>
                <strong>{total.toLocaleString("ru-RU")} ₽</strong>
              </div>
            </div>

            {error && <p className="account-error" role="alert">{error}</p>}

            <div className="modal-actions">
              <button type="button" className="btn btn--secondary" onClick={onClose}>
                Отмена
              </button>
              <button type="button" className="btn btn--primary" disabled={busy} onClick={proceedToPayment}>
                Перейти к оплате
              </button>
            </div>
          </div>
        )}

        {step === "payment" && preorder && (
          <div className="booking-modal-body">
            <PaymentForm
              userId={userId}
              preorderId={preorder.id}
              amount={preorder.total_price ?? total}
              server={preorder.source === "server"}
              onSuccess={paymentSucceeded}
              onCancel={onClose}
            />
          </div>
        )}

        {step === "success" && preorder && (
          <div className="booking-success-view">
            <span className="eyebrow">Заказ оформлен</span>
            <h2>Поездка подтверждена</h2>

            <p className="order-id-highlight">
              Номер бронирования: <strong>#{preorder.id}</strong>
            </p>

            <div className="success-summary-box">
              <div className="summary-row">
                <span>Маршрут</span>
                <strong>{preorder.departure_point} → {preorder.destination_point}</strong>
              </div>
              <div className="summary-row">
                <span>Пассажиров</span>
                <strong>{preorder.seats_count}</strong>
              </div>
              <div className="summary-row">
                <span>Стоимость</span>
                <strong>{total.toLocaleString("ru-RU")} ₽</strong>
              </div>
            </div>

            <QrTicket order={preorder} />
            <p className="success-hint">
              {preorder.source === "server"
                ? "Места зарезервированы. Оплата тестовая."
                : "Заказ сохранён в этом браузере. Место в автобусе не резервируется, деньги не списываются."}
            </p>

            <div className="modal-actions">
              <button type="button" className="btn btn--secondary" onClick={onClose}>
                Закрыть
              </button>
              <button
                type="button"
                className="btn btn--primary"
                onClick={() => navigate("/my-trips")}
              >
                Перейти в «Мои поездки»
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}