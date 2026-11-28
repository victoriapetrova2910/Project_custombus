import { BookingApiError } from "../api/preorders";
import { quoteRide, type RideQuote, type RideRequest } from "../api/rides";
import { isPointWithinCoverage } from "../mapCoverage";
import { FARE_PER_PASSENGER } from "../fare";
import { useEffect, useMemo, useState } from "react";
import {
  Link,
  useLocation,
  useNavigate,
  useSearchParams,
} from "react-router-dom";

import { useDemoAccount } from "../account/useDemoAccount";
import { AVERAGE_BUS_SPEED_KMH, formatRoadDistance, getDrivingRoute, type DrivingResult, type RoadWaypoint } from "../api/driveTime";
import { listServiceStops, type ServiceStop } from "../api/stops";
import type { TripRoute, TripSearchItem } from "../api/trips";
import BookingModal from "../components/BookingModal";
import ScheduledResults from "../components/ScheduledResults";
import ServiceMap from "../components/LazyServiceMap";
import SearchStatus, { type SearchState } from "../components/SearchStatus";
import TripCard, { type RideMode, type RidePreview } from "../components/TripCard";

const MAX_ROAD_OFFSET_METERS = 200;

function nearbyRoadPoint(point: RoadWaypoint | undefined) {
  return point && Number.isFinite(point.offsetMeters) && point.offsetMeters <= MAX_ROAD_OFFSET_METERS &&
    isPointWithinCoverage(point) ? point : undefined;
}

function meetingLabel(address: string, road: RoadWaypoint | undefined) {
  return road ? "У дороги рядом с адресом «" + address + "»" : address;
}

const initialRide: RidePreview = {
  pickupMinutes: 12,
  rideMinutes: null,
  availableSeats: 10,
  pricePerSeat: FARE_PER_PASSENGER,
};

export default function SearchPage() {
  const [params] = useSearchParams();
  const location = useLocation();
  const navigate = useNavigate();
  const { profile } = useDemoAccount();

  const [now, setNow] = useState(() => Date.now());
  const [attempt, setAttempt] = useState(0);
  const [isBookingModalOpen, setIsBookingModalOpen] = useState(false);

  const [selection, setSelection] = useState<{ searchUrl: string; route: TripRoute }>();
  const searchUrl = location.pathname + location.search;
  const activeRoute = selection?.searchUrl === searchUrl ? selection.route : undefined;
  const resumeBooking = location.state?.resumeBooking === true;

  const mode: RideMode = params.get("mode") === "scheduled" ? "scheduled" : "now";
  const from = params.get("from")?.trim() ?? "";
  const to = params.get("to")?.trim() ?? "";
  const date = params.get("date") ?? "";
  const time = params.get("time") ?? "";
  const fromStopId = Number(params.get("from_stop_id"));
  const toStopId = Number(params.get("to_stop_id"));

  const fromPoint = params.has("from_lat") && params.has("from_lon")
    ? [params.get("from_lat"), params.get("from_lon")].join(",") : undefined;
  const toPoint = params.has("to_lat") && params.has("to_lon")
    ? [params.get("to_lat"), params.get("to_lon")].join(",") : undefined;
  const fromAddress = params.get("from_address") === "1";
  const toAddress = params.get("to_address") === "1";
  const addressSelected = fromAddress || toAddress;
  const flexible = mode === "scheduled" && Boolean(fromPoint && toPoint);
  const usesRidePlanning = mode === "now" || flexible;
  const timeMode = params.get("time_mode") === "arrival" ? "arrival" : "departure";
  const requestedTime = date && time ? new Date(date + "T" + time + "+03:00") : null;

  const endpoints = useMemo(() => {
    if (!fromPoint || !toPoint) return undefined;
    const [start, end] = [[fromPoint, from], [toPoint, to]].map(([point, label]) => {
      const [latitude, longitude] = point.split(",").map((value) => value.trim() ? Number(value) : NaN);
      return { latitude, longitude, label };
    });
    return { start, end };
  }, [fromPoint, toPoint, from, to]);
  const needsStopCheck = Boolean(endpoints &&
    (!isPointWithinCoverage(endpoints.start) || !isPointWithinCoverage(endpoints.end)));
  const [primaryStops, setPrimaryStops] = useState<ServiceStop[]>();
  useEffect(() => {
    if (!needsStopCheck || primaryStops) return;
    const controller = new AbortController();
    listServiceStops(controller.signal, "map").then(
      (stops) => { if (!controller.signal.aborted) setPrimaryStops(stops); },
      () => { if (!controller.signal.aborted) setPrimaryStops([]); },
    );
    return () => controller.abort();
  }, [needsStopCheck, primaryStops]);

  function isAllowedPoint(point: { latitude: number; longitude: number }, stopId: number, isAddress: boolean) {
    return isPointWithinCoverage(point) || (!isAddress && Boolean(primaryStops?.some((stop) =>
      stop.id === stopId && stop.latitude === point.latitude && stop.longitude === point.longitude
    )));
  }

  const pointsInZone = Boolean(endpoints &&
    isAllowedPoint(endpoints.start, fromStopId, fromAddress) &&
    isAllowedPoint(endpoints.end, toStopId, toAddress));
  const hasCoordinates = Boolean(fromPoint || toPoint);
  const routeKey = pointsInZone && fromPoint !== toPoint ? fromPoint + ";" + toPoint : undefined;
  const [driveTime, setDriveTime] = useState<{ key: string; attempt: number; result: DrivingResult }>();
  useEffect(() => {
    if (!routeKey) return;
    const controller = new AbortController();
    void getDrivingRoute(routeKey, controller.signal).then((result) => {
      if (!controller.signal.aborted) {
        setNow(Date.now());
        setDriveTime({ key: routeKey, attempt, result });
      }
    });
    return () => controller.abort();
  }, [routeKey, attempt]);
  const drivingResult = driveTime?.key === routeKey && driveTime?.attempt === attempt ? driveTime?.result : undefined;
  const waypoints = drivingResult?.state === "found" ? drivingResult.waypoints : undefined;
  const pickupRoad = fromAddress ? nearbyRoadPoint(waypoints?.[0]) : undefined;
  const dropoffRoad = toAddress ? nearbyRoadPoint(waypoints?.[1]) : undefined;
  const roadPointMissing = drivingResult?.state === "found" &&
    ((fromAddress && !pickupRoad) || (toAddress && !dropoffRoad));
  const mapJourney = useMemo(() => {
    if (!endpoints || (fromAddress && !pickupRoad) || (toAddress && !dropoffRoad)) return undefined;
    return {
      start: pickupRoad ? { ...pickupRoad, label: meetingLabel(endpoints.start.label, pickupRoad) } : endpoints.start,
      end: dropoffRoad ? { ...dropoffRoad, label: meetingLabel(endpoints.end.label, dropoffRoad) } : endpoints.end,
      geometry: drivingResult?.state === "found" ? drivingResult.geometry : undefined,
    };
  }, [endpoints, fromAddress, toAddress, pickupRoad, dropoffRoad, drivingResult]);
  const request: RideRequest | undefined = mapJourney && usesRidePlanning ? {
    origin: { ...mapJourney.start, stop_id: !fromAddress && fromStopId > 0 ? fromStopId : undefined },
    destination: { ...mapJourney.end, stop_id: !toAddress && toStopId > 0 ? toStopId : undefined },
    mode, time_mode: timeMode,
    departure_time: requestedTime && Number.isFinite(requestedTime.getTime()) ? requestedTime.toISOString() : undefined,
    seats_count: Number(params.get("passengers")) || 1,
  } : undefined;
  const quoteKey = request && (mode === "now" || request.departure_time) ? JSON.stringify(request) : undefined;
  const [quoteState, setQuoteState] = useState<{ key: string; attempt: number; quote?: RideQuote; error?: string; status?: number }>();
  useEffect(() => {
    if (!quoteKey) return;
    const controller = new AbortController();
    quoteRide(JSON.parse(quoteKey) as RideRequest, controller.signal).then(
      (quote) => { if (!controller.signal.aborted) setQuoteState({ key: quoteKey, attempt, quote }); },
      (cause) => { if (!controller.signal.aborted) setQuoteState({
        key: quoteKey, attempt, status: cause instanceof BookingApiError ? cause.status : 503, error: cause instanceof Error ? cause.message : "Не удалось найти транспорт.",
      }); },
    );
    return () => controller.abort();
  }, [quoteKey, attempt]);
  const quote = quoteState?.key === quoteKey && quoteState?.attempt === attempt ? quoteState?.quote : undefined;
  const quoteError = quoteState?.key === quoteKey && quoteState?.attempt === attempt ? quoteState?.error : undefined;
  const ride: RidePreview = {
    ...initialRide,
    availableSeats: quote?.available_seats ?? 0,
    pickupMinutes: quote ? Math.max(0, Math.ceil((Date.parse(quote.departure_time) - now) / 60000)) : initialRide.pickupMinutes,
    rideMinutes: quote?.ride_minutes ?? (drivingResult?.state === "found" ? drivingResult.minutes : null),
  };

  const estimatedDeparture = quote ? new Date(quote.departure_time) : flexible && timeMode === "arrival" && requestedTime && ride.rideMinutes !== null
    ? new Date(requestedTime.getTime() - ride.rideMinutes * 60_000) : requestedTime;
  const leadMinutes = estimatedDeparture ? (estimatedDeparture.getTime() - now) / 60_000 : NaN;
  const outsideBookingWindow = flexible && drivingResult?.state === "found" &&
    !(leadMinutes >= 30 && leadMinutes <= 48 * 60);

  const passengerCount = Number(params.get("passengers"));
  const passengers =
    Number.isInteger(passengerCount) && passengerCount > 0 ? passengerCount : 1;
  const searchState: SearchState = quoteError ? (quoteState?.status === 409 ? "empty" : "error") : usesRidePlanning && quoteKey && !quote ? "loading" : passengers > (quote?.available_seats ?? 10)
    ? "empty"
    : roadPointMissing || outsideBookingWindow ? "empty" : !routeKey ? "error" : quote ? "found" : drivingResult?.state ?? "loading";
  const searchDescription = quoteError ? quoteError : passengers > (quote?.available_seats ?? 10)
    ? "Недостаточно мест для этого заказа."
    : roadPointMissing
      ? "Рядом с выбранным адресом не удалось найти точку на дороге в зоне обслуживания. Выберите остановку или другую точку на карте."
      : outsideBookingWindow
        ? "Расчётное время посадки выходит за пределы окна бронирования. Выберите другое время."
        : searchState === "empty"
          ? "Для выбранных точек дорожный маршрут недоступен. Попробуйте другие точки."
      : !routeKey
        ? "Координаты точек не переданы. Выберите маршрут на карте."
        : undefined;

  const validRoute = Boolean(
    (!hasCoordinates || pointsInZone) &&
    from &&
      to &&
      (mode === "now"
        ? (fromPoint && toPoint ? fromPoint !== toPoint : from.toLowerCase() !== to.toLowerCase())
        : requestedTime && Number.isFinite(requestedTime.getTime()) && passengers <= 10 &&
          (flexible ? endpoints : Number.isSafeInteger(fromStopId) && fromStopId > 0 &&
            Number.isSafeInteger(toStopId) && toStopId > 0 && fromStopId !== toStopId)),
  );

  const formattedDate = date ? date.split("-").reverse().join(".") : "";

  function showRoute(trip: TripSearchItem) {
    setSelection({
      searchUrl,
      route: { tripId: trip.trip_id, fromStopId: trip.from_stop.id, toStopId: trip.to_stop.id },
    });
  }

  function bookScheduled(trip: TripSearchItem) {
    const booking = new URLSearchParams(params);
    booking.set("trip_id", String(trip.trip_id));
    booking.set("trip_departure", trip.departure_time);
    booking.set("seats", String(trip.available_seats));
    navigate("/booking?" + booking);
  }

  function handleBook() {
    if (profile) {
      setIsBookingModalOpen(true);
      return;
    }

    navigate("/login", {
      state: { from: searchUrl, resumeBooking: true },
    });
  }

  function handleCloseBooking() {
    setIsBookingModalOpen(false);

    if (resumeBooking) {
      navigate(searchUrl, { replace: true, state: null });
    }
  }

  return (
    <main className="workspace workspace--map-overlay">
      <section className="results-panel">
        <Link to="/" className="results-back">
          ← Изменить маршрут
        </Link>

        <div className="results-heading">
          <span className="eyebrow">
            {mode === "now" ? "Поездка сейчас" : "Предварительный заказ"}
          </span>

          <h1>Поиск транспорта</h1>

          <p>
            {mode === "now"
              ? "Подбираем подходящий микроавтобус."
              : "Проверяем возможность поездки на выбранное время."}
          </p>
        </div>

        {validRoute ? (
          <>
            {addressSelected && (
              <p className="map-picker__notice" role="status">При выборе адреса возможны незначительные задержки.</p>
            )}
            <div className="ride-summary">
              <div className="ride-summary__point">
                <span className="route-dot route-dot--start" />
                <div>
                  <small>Откуда</small>
                  <strong>{from}</strong>
                  {pickupRoad && <small>Подойдите к точке А на карте{pickupRoad.name ? " · " + pickupRoad.name : ""}</small>}
                </div>
              </div>

              <div className="ride-summary__point">
                <span className="route-dot route-dot--finish" />
                <div>
                  <small>Куда</small>
                  <strong>{to}</strong>
                  {dropoffRoad && <small>Высадка в точке В на дороге{dropoffRoad.name ? " · " + dropoffRoad.name : ""}</small>}
                </div>
              </div>

              <div className="ride-summary__extra">
                <span>Пассажиры: {passengers}</span>
                {mode === "scheduled" && (
                  <span>{timeMode === "arrival" ? "Прибыть к " : "Отправление "}{formattedDate} в {time}</span>
                )}
              </div>
              {drivingResult?.state === "found" && !roadPointMissing && (
                <div className="ride-summary__extra">
                  <span>По дорогам: {formatRoadDistance(drivingResult.distanceMeters)}</span>
                  {!usesRidePlanning && <span>Оценка в пути: ≈ {drivingResult.minutes} мин при {AVERAGE_BUS_SPEED_KMH} км/ч</span>}
                </div>
              )}
            </div>

            {!usesRidePlanning ? (
              <ScheduledResults
                key={`${fromStopId}:${toStopId}:${date}:${time}:${passengers}`}
                fromStopId={fromStopId}
                toStopId={toStopId}
                date={date}
                time={time}
                timeMode={timeMode}
                passengers={passengers}
                activeTripId={activeRoute?.tripId}
                onShowRoute={showRoute}
                onBook={bookScheduled}
              />
            ) : (
              <>
                <div className="demo-warning">
                  {flexible
                    ? "Подбираем общий маршрут с учётом предзаказов и свободных автобусов."
                    : "Проверяем доступность автобусов в автопарке прототипа."}
                </div>

                <SearchStatus state={searchState} description={searchDescription} />
                {(searchState === "error" || quoteError) && routeKey && (
                  <button type="button" className="btn btn--secondary" onClick={() => setAttempt((count) => count + 1)}>
                    Повторить поиск
                  </button>
                )}

                {searchState === "found" && (
                  <>
                    {flexible && timeMode === "arrival" && estimatedDeparture && (
                      <p>Расчётная посадка в {new Intl.DateTimeFormat("ru-RU", {
                        timeZone: "Europe/Moscow", day: "numeric", month: "long", hour: "2-digit", minute: "2-digit",
                      }).format(estimatedDeparture)}</p>
                    )}
                    {quote && <p>
                      {quote.shared ? "Попутная поездка" : "Найден автобус"} · {quote.vehicle}.
                      Посадка {new Date(quote.departure_time).toLocaleTimeString("ru-RU", { timeZone: "Europe/Moscow", hour: "2-digit", minute: "2-digit" })},
                      прибытие ≈ {new Date(quote.arrival_time).toLocaleTimeString("ru-RU", { timeZone: "Europe/Moscow", hour: "2-digit", minute: "2-digit" })}.
                    </p>}
                    {quote?.shared && <ol className="shared-itinerary">
                      {quote.stops.map((stop, index) => <li key={index}>
                        {new Date(stop.time).toLocaleTimeString("ru-RU", { timeZone: "Europe/Moscow", hour: "2-digit", minute: "2-digit" })} · {stop.name}
                      </li>)}
                    </ol>}
                    <TripCard
                      ride={ride}
                      mode={mode}
                      passengers={passengers}
                      onBook={handleBook}
                    />

                    {profile && (isBookingModalOpen || resumeBooking) && (
                      <BookingModal
                        userId={profile.id}
                        onClose={handleCloseBooking}
                        ride={{
                          tripId: 1,
                          request,
                          from: meetingLabel(from, pickupRoad),
                          to: meetingLabel(to, dropoffRoad),
                          departureTime: quote?.departure_time,
                          pickupMinutes: initialRide.pickupMinutes,
                          pricePerSeat: initialRide.pricePerSeat,
                          availableSeats: quote?.available_seats ?? 0,
                          passengers,
                          mode,
                        }}
                      />
                    )}
                  </>
                )}
              </>
            )}
          </>
        ) : (
          <div className="demo-warning">
            {needsStopCheck && !primaryStops
              ? "Проверяем выбранные остановки…"
              : hasCoordinates && !pointsInZone
                ? "Выберите остановку сервиса или адрес внутри зоны обслуживания."
                : "Параметры поездки не заполнены. Вернитесь на главную страницу и выберите маршрут."}
          </div>
        )}
      </section>

      <div className="workspace__map workspace__map--results">
        <ServiceMap route={activeRoute} journey={validRoute && !activeRoute && mapJourney ? { ...mapJourney, geometry: quote?.geometry ?? mapJourney.geometry } : undefined} />
      </div>
    </main>
  );
}