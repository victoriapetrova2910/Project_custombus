import { FARE_PER_PASSENGER } from "../fare";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useDemoAccount } from "../account/useDemoAccount";
import BookingModal from "../components/BookingModal";

function positiveInteger(value: string | null, fallback: number) {
  const number = Number(value);
  return Number.isInteger(number) && number > 0 ? number : fallback;
}

export default function BookingPage() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const { profile } = useDemoAccount();

  if (!profile) return null;

  const date = params.get("date");
  const time = params.get("time");
  const seats = positiveInteger(params.get("seats"), 5);
  const fromStopId = positiveInteger(params.get("from_stop_id"), 0);
  const toStopId = positiveInteger(params.get("to_stop_id"), 0);
  const tripId = positiveInteger(params.get("trip_id"), 0);
  const segment = tripId && fromStopId && toStopId ? { fromStopId, toStopId } : undefined;
  const scheduledDeparture = params.get("trip_departure");
  const passengers = Math.min(positiveInteger(params.get("passengers"), 1), seats);

  return (
    <BookingModal
      userId={profile.id}
      onClose={() => navigate(`/search?${params.toString()}`)}
      ride={{
        tripId: tripId || 1,
        segment,
        from: params.get("from") || "Метро Прокшино",
        to: params.get("to") || "Коммунарка",
        departureTime: scheduledDeparture ? scheduledDeparture + "+03:00" : date && time ? `${date}T${time}:00` : undefined,
        pickupMinutes: 12,
        pricePerSeat: FARE_PER_PASSENGER,
        availableSeats: segment ? Math.min(seats, 10) : seats,
        passengers,
        mode: date && time ? "scheduled" : "now",
      }}
    />
  );
}