import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import "./DispatcherPage.css";
import { listStoredDemoOrders } from "../account/demoOrders";
import { requestBookingApi } from "../api/preorders";
import BoardingCheck from "../components/BoardingCheck";
import KPI from "../components/dashboard/KPI";
import DemandChart, { type DemandPoint } from "../components/dashboard/DemandChart";
import CancellationChart, {
  type CancellationCategory,
} from "../components/dashboard/CancellationChart";
import LoadChart, { type ZoneLoad } from "../components/dashboard/LoadChart";

const ServiceMap = lazy(() => import("../components/ServiceMap"));

type DispatcherTrip = {
  id: number;
  busNumber: string;
  zone: string;
  route: string;
  departureTime: string;
  totalSeats: number;
  occupiedSeats: number;
  stops?: {
    sequence: number;
    stopId: number;
    name: string;
    time: string;
    boarding: number;
    alighting: number;
    availableAfterStop: number | null;
  }[];
  status: "scheduled" | "in_progress" | "completed" | "cancelled";
};

type ShiftBooking = {
  id: number;
  tripId: number | null;
  route: string;
  pickupTime: string;
  seats: number;
  status: string;
};

const bookingStatuses: Record<string, string> = {
  pending: "Ожидает оплаты",
  confirmed: "Подтверждён",
  cancelled: "Отменён",
  completed: "Завершён",
  boarded: "Посадка отмечена",
  no_show: "Неявка",
};

const shiftDate = new Intl.DateTimeFormat("sv-SE", { timeZone: "Europe/Moscow" });
const hourInMoscow = new Intl.DateTimeFormat("ru-RU", { timeZone: "Europe/Moscow", hour: "2-digit", hourCycle: "h23" });
const refreshedTime = new Intl.DateTimeFormat("ru-RU", { timeZone: "Europe/Moscow", hour: "2-digit", minute: "2-digit", second: "2-digit" });
const refreshInterval = 10_000;

const pickupTime = new Intl.DateTimeFormat("ru-RU", {
  timeZone: "Europe/Moscow", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit",
});

function ShiftBookings({ items, demo }: { items: ShiftBooking[]; demo?: boolean }) {
  if (!items.length) {
    return <p>{demo ? "В этом браузере нет демозаказов на выбранную дату." : "На рейсы этой смены пока нет предзаказов."}</p>;
  }
  return (
    <div className="table-responsive" role="region" aria-label={demo ? "Демозаказы" : "Предзаказы на рейсы"} tabIndex={0}>
      <table className="trips-table">
        <thead>
          <tr>
            <th scope="col">Заказ</th>
            {!demo && <th scope="col">Рейс</th>}
            <th scope="col">Маршрут</th>
            <th scope="col">Посадка</th>
            <th scope="col">Мест</th>
            <th scope="col">Статус</th>
          </tr>
        </thead>
        <tbody>
          {items.map((item, index) => (
            <tr key={demo ? index : item.id}>
              <td>#{item.id}</td>
              {!demo && <td>{item.tripId ? "#" + item.tripId : "—"}</td>}
              <td>{item.route}</td>
              <td>{item.pickupTime}</td>
              <td>{item.seats}</td>
              <td>{bookingStatuses[item.status] ?? item.status}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

type Shift = {
  unfinishedTrips?: { id: number; date: string; route: string }[];
  availableDates?: string[];
  cancellationReasons?: { reason: string; count: number }[];
  bookings: ShiftBooking[];
  trips: DispatcherTrip[];
  kpi: { totalPreorders: number; completedTrips: number; cancelledTrips: number; noShowCount: number; avgFleetLoad: number };
  metrics: {
    sharedTrips?: number;
    averagePickupDelayMinutes?: number | null;
    onTimeBoardingPercent?: number | null;
    cancellationRate: number;
    noShowRate: number;
    averagePassengersPerCompletedTrip: number | null;
    fulfillmentRate: number;
  };
  demand: DemandPoint[];
  cancellations: CancellationCategory[];
  zones: ZoneLoad[];
};

function todayInMoscow() {
  return shiftDate.format(new Date());
}

export default function DispatcherPage({ onExit }: { onExit: () => void }) {
  const sections = { trips: "Рейсы", bookings: "Бронирования", boarding: "Посадка", analytics: "Аналитика" };
  const [section, setSection] = useState<keyof typeof sections>("trips");
  const [activeTripId, setActiveTripId] = useState<number>();
  const [vehicles, setVehicles] = useState<{ id: number; plate: string; capacity: number; available: boolean }[]>([]);
  const [selectedVehicle, setSelectedVehicle] = useState("");
  const [vehicleError, setVehicleError] = useState("");
  useEffect(() => {
    if (!activeTripId) return;
    const controller = new AbortController();
    requestBookingApi<typeof vehicles>("/dispatcher/vehicles?trip_id=" + activeTripId, { signal: controller.signal }).then(
      (items) => { if (!controller.signal.aborted) { setVehicles(items); setVehicleError(""); } },
      (cause) => { if (!controller.signal.aborted) setVehicleError(cause instanceof Error ? cause.message : "Не удалось загрузить автобусы."); },
    );
    return () => controller.abort();
  }, [activeTripId]);
  const [selectedZone, setSelectedZone] = useState("all");
  const [selectedStatus, setSelectedStatus] = useState("all");

  const [date, setDate] = useState(todayInMoscow);
  const [demoOrders, setDemoOrders] = useState(listStoredDemoOrders);
  const [shift, setShift] = useState<Shift>();
  const [loadError, setLoadError] = useState("");
  const [updatedAt, setUpdatedAt] = useState<number>();
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [revision, setRevision] = useState(0);
  const [busy, setBusy] = useState(false);
  const [orderId, setOrderId] = useState("");
  useEffect(() => {
    function refresh() {
      setDemoOrders(listStoredDemoOrders());
      setRevision((value) => value + 1);
    }
    window.addEventListener("focus", refresh);
    window.addEventListener("storage", refresh);
    return () => {
      window.removeEventListener("focus", refresh);
      window.removeEventListener("storage", refresh);
    };
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    let timer: number | undefined;
    async function load() {
      try {
        const data = await requestBookingApi<Shift>("/dispatcher/shift?on_date=" + date, {
          signal: AbortSignal.any([controller.signal, AbortSignal.timeout(7000)]),
        });
        if (controller.signal.aborted) return;
        setShift(data);
        setUpdatedAt(Date.now());
        setLoadError("");
      } catch {
        if (!controller.signal.aborted) setLoadError("Не удалось обновить данные смены.");
      } finally {
        if (!controller.signal.aborted) timer = window.setTimeout(() => void load(), refreshInterval);
      }
    }
    void load();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [date, revision]);

  async function runAction(path: string, success: string) {
    if (busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await requestBookingApi<{ assignments?: { vehicle_id: number | null }[] }>(
        "/dispatcher/" + path, { method: "POST" },
      );
      const counts = result.assignments;
      const assigned = counts?.filter((item) => item.vehicle_id !== null).length ?? 0;
      const waiting = (counts?.length ?? 0) - assigned;
      setNotice(!counts ? success : counts.length === 0
        ? "На эту дату нет предстоящих рейсов без назначенного автобуса."
        : "Назначено автобусов: " + assigned + ". Ожидают назначения: " + waiting + ".");
      setRevision((value) => value + 1);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Операция не выполнена.");
    } finally {
      setBusy(false);
    }
  }

  const demoBookings = demoOrders.flatMap((order) => {
    const departure = new Date(order.departure_time);
    if (!Number.isFinite(departure.getTime()) || shiftDate.format(departure) !== date) return [];
    return [{
      id: order.id, tripId: null, route: order.departure_point + " → " + order.destination_point,
      pickupTime: pickupTime.format(departure), seats: order.seats_count,
      hour: hourInMoscow.format(departure) + ":00",
      status: order.demo_boarded_at ? "boarded" : order.status,
    }];
  });
  const demoByHour = new Map<string, number>();
  for (const order of demoBookings) {
    if (order.status !== "cancelled") demoByHour.set(order.hour, (demoByHour.get(order.hour) ?? 0) + 1);
  }
  const demand = shift?.demand.map((item) => ({ ...item, demo: demoByHour.get(item.hour) ?? 0 })) ?? [];
  const rows = shift?.trips ?? [];
  const unassigned = rows.filter((trip) => trip.status === "scheduled" && trip.busNumber === "Ожидает назначения");
  const onLine = rows.filter((trip) => trip.status === "in_progress").length;
  const activeTrip = rows.find((trip) => trip.id === activeTripId);
  const firstStopId = Number(activeTrip?.stops?.[0]?.stopId);
  const lastStopId = Number(activeTrip?.stops?.at(-1)?.stopId);
  const mapRoute = useMemo(() => (
    activeTripId && firstStopId && lastStopId && firstStopId !== lastStopId
      ? { tripId: activeTripId, fromStopId: firstStopId, toStopId: lastStopId }
      : undefined
  ), [activeTripId, firstStopId, lastStopId]);
  const zones = [...new Set(rows.map((trip) => trip.zone))];
  const filteredTrips = rows.filter((trip) => {
    const matchesZone = selectedZone === "all" || trip.zone === selectedZone;
    const matchesStatus = selectedStatus === "unassigned"
      ? unassigned.includes(trip)
      : selectedStatus === "all" || trip.status === selectedStatus;
    return matchesZone && matchesStatus;
  });

  const statuses = {
    scheduled: { label: "Запланирован", className: "pending" },
    in_progress: { label: "На линии", className: "confirmed" },
    completed: { label: "Завершён", className: "completed" },
    cancelled: { label: "Отменён", className: "cancelled" },
  };

  return (
    <main className="dispatcher-page dispatcher-console">
      <div className="console-layout">
        <aside className="console-sidebar">
          <p>Рабочая смена</p>
          <nav aria-label="Разделы рабочей смены">
            {(Object.keys(sections) as (keyof typeof sections)[]).map((key) => (
              <button key={key} type="button" aria-current={section === key ? "page" : undefined}
                onClick={() => setSection(key)}>{sections[key]}</button>
            ))}
          </nav>
          <button type="button" className="console-sign-out" onClick={onExit}>Выйти из аккаунта</button>
        </aside>
        <div className="console-content">
          <div className="console-toolbar">
            <div className="console-title">
              <h1>{section === "trips" ? "Диспетчерская смена" : sections[section]}</h1>
              {section === "trips" && <p>Рейсы и назначение автобусов</p>}
            </div>
            <div className="shift-actions">
              <label className="form-field">
                <span>Дата смены</span>
                <input type="date" value={date} onChange={(event) => {
                  if (!event.target.value) return;
                  setShift(undefined);
                  setUpdatedAt(undefined);
                  setLoadError("");
                  setError("");
                  setNotice("");
                  setSelectedZone("all");
                  setActiveTripId(undefined);
                  setDate(event.target.value);
                }} />
              </label>
              {section === "trips" && (
                <button className="btn btn--primary" type="button" disabled={busy}
                  onClick={() => void runAction("plan?on_date=" + date, "План обновлён.")}>
                  Назначить автобусы
                </button>
              )}
            </div>
          </div>

          {!!shift?.unfinishedTrips?.length && <div className="console-alert" role="status">
            <strong>Есть незавершённые рейсы прошлых смен</strong>
            <p>Их автобусы остаются занятыми. Проверьте фактическое завершение рейсов.</p>
            <div className="account-actions">{shift.unfinishedTrips.map((trip) =>
              <button key={trip.id} type="button" className="btn btn--secondary" onClick={() => {
                setDate(trip.date); setSection("trips"); setSelectedStatus("in_progress");
                setSelectedZone("all"); setActiveTripId(trip.id); setShift(undefined);
              }}>Рейс №{trip.id} · {trip.date.split("-").reverse().join(".")}</button>)}
            </div>
          </div>}
          {error && <p className="console-alert" role="alert">{error}</p>}
          {notice && <p className="console-notice" role="status">{notice}</p>}
          {loadError && section === "trips" && <p className="console-alert" role="status">{loadError}</p>}
          {section === "trips" && shift && (
            <div className="console-summary">
              <button type="button" aria-pressed={selectedStatus === "all"} onClick={() => { setSelectedZone("all"); setSelectedStatus("all"); }}>Всего рейсов <strong>{rows.length}</strong></button>
              <button type="button" aria-pressed={selectedStatus === "in_progress"} onClick={() => { setSelectedZone("all"); setSelectedStatus("in_progress"); }}>На линии <strong>{onLine}</strong></button>
              <button type="button" aria-pressed={selectedStatus === "unassigned"} onClick={() => { setSelectedZone("all"); setSelectedStatus("unassigned"); }}>Без автобуса <strong>{unassigned.length}</strong></button>
            </div>
          )}
          {section === "trips" && shift && rows.length === 0 && !!shift.availableDates?.length && <div className="console-notice">
            <p>На эту дату пока нет рейсов. Можно открыть смену с сохранёнными поездками.</p>
            <div className="account-actions">{shift.availableDates.slice(0, 3).map((day) =>
              <button key={day} type="button" className="btn btn--secondary" onClick={() => { setShift(undefined); setDate(day); }}>
                {day.split("-").reverse().join(".")}
              </button>)}</div>
          </div>}
          {section === "trips" && unassigned.length > 0 && (
            <p className="console-alert">
              <strong>Ожидают назначения автобуса</strong>
              {" · "}{unassigned.slice(0, 3).map((trip) => "№" + trip.id + " в " + trip.departureTime).join(", ")}
              {unassigned.length > 3 && " и ещё " + (unassigned.length - 3)}
            </p>
          )}
          <section hidden={section !== "analytics"} className="dispatcher-section shift-dashboard" aria-labelledby="analytics-heading">
            <div className="table-card__header">
              <div>
                <h2 id="analytics-heading">Аналитика смены</h2>
                <p>За выбранную дату · обновление каждые 10 секунд</p>
              </div>
              <button type="button" className="btn btn--secondary" onClick={() => {
                setDemoOrders(listStoredDemoOrders());
                setRevision((value) => value + 1);
              }}>Обновить аналитику</button>
            </div>
            {updatedAt && <p className="shift-updated">Последнее обновление в {refreshedTime.format(updatedAt)} по Москве</p>}
            {loadError && <p role="status" className="shift-updated">{loadError} Повторим автоматически.</p>}
            {shift ? (
              <>
                <KPI data={shift.kpi} demoCount={demoBookings.length} />
                <dl className="kpi-grid">
                  <div className="kpi-card"><dt>Совместные рейсы</dt><dd>{shift.metrics.sharedTrips ?? 0}</dd><dd className="kpi-card__detail">С двумя и более активными заказами</dd></div>
                  <div className="kpi-card"><dt>Опоздание на посадку</dt><dd>{shift.metrics.averagePickupDelayMinutes ?? "—"}</dd><dd className="kpi-card__detail">В среднем, минут · по отметкам посадки</dd></div>
                  <div className="kpi-card"><dt>Посадка вовремя</dt><dd>{shift.metrics.onTimeBoardingPercent == null ? "—" : shift.metrics.onTimeBoardingPercent + "%"}</dd><dd className="kpi-card__detail">Отклонение до 5 минут</dd></div>
                </dl>
                <p className="shift-updated">Реализация брони: {shift.metrics.fulfillmentRate}% · Пассажиров на завершённый рейс: {shift.metrics.averagePassengersPerCompletedTrip ?? "—"}</p>
                {!!shift.cancellationReasons?.length && <div className="console-notice">
                  <strong>Причины отмен</strong>
                  {shift.cancellationReasons.map((item) => <p key={item.reason}>{item.reason} · {item.count}</p>)}
                </div>}
                <div className="charts-grid">
                  <DemandChart data={demand} />
                  <LoadChart zones={shift.zones} />
                  <CancellationChart categories={shift.cancellations} />
                </div>
              </>
            ) : !loadError && <p role="status" className="shift-updated">Загружаем данные смены…</p>}
          </section>

          <section hidden={section !== "trips"} className="dispatcher-section" aria-labelledby="trips-heading">
            <div className="table-card__header">
              <div>
                <h2 id="trips-heading">Список рейсов</h2>
                <p aria-live="polite">
                  Показано рейсов: {filteredTrips.length} из {rows.length}
                </p>
              </div>

              <div className="table-filters">
                <select
                  className="filter-select"
                  aria-label="Зона рейса"
                  value={selectedZone}
                  onChange={(event) => setSelectedZone(event.target.value)}
                >
                  <option value="all">Все зоны</option>
                  {zones.map((zone) => <option key={zone} value={zone}>{zone}</option>)}
                </select>

                <select
                  className="filter-select"
                  aria-label="Статус рейса"
                  value={selectedStatus}
                  onChange={(event) => setSelectedStatus(event.target.value)}
                >
                  <option value="all">Все статусы</option>
                  <option value="unassigned">Без автобуса</option>
                  <option value="scheduled">Запланирован</option>
                  <option value="in_progress">На линии</option>
                  <option value="completed">Завершён</option>
                  <option value="cancelled">Отменён</option>
                </select>
              </div>
            </div>

            <div className="table-responsive" role="region" aria-label="Таблица рейсов" tabIndex={0}>
              <table className="trips-table">
                <thead>
                  <tr>
                    <th scope="col">№</th>
                    <th scope="col">Транспорт</th>
                    <th scope="col">Зона</th>
                    <th scope="col">Маршрут</th>
                    <th scope="col">Отправление</th>
                    <th scope="col" title="Наиболее загруженный участок рейса">Пиковая загрузка</th>
                    <th scope="col">Статус рейса</th>
                    <th scope="col">Действие</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredTrips.length === 0 && (
                    <tr>
                      <td colSpan={8} className="trips-table__empty">
                        {shift ? "На выбранную дату рейсов по этим фильтрам нет. При оформлении поездки по заявке сервис создаёт рейс и назначает свободный автобус." : loadError || "Загружаем рейсы…"}
                      </td>
                    </tr>
                  )}

                  {filteredTrips.map((trip) => {
                    const load = trip.totalSeats > 0 ? Math.round(trip.occupiedSeats / trip.totalSeats * 100) : 0;
                    const status = trip.status === "scheduled" && trip.busNumber === "Ожидает назначения"
                      ? { label: "Без автобуса", className: "unassigned" }
                      : statuses[trip.status];

                    return (
                      <tr key={trip.id}>
                        <td><strong>#{trip.id}</strong></td>
                        <td><span className="bus-number-badge">{trip.busNumber}</span></td>
                        <td>{trip.zone}</td>
                        <td className="route-cell">
                          <button type="button" className="console-route-link" aria-expanded={activeTripId === trip.id}
                            onClick={() => setActiveTripId(activeTripId === trip.id ? undefined : trip.id)}>
                            {trip.route}
                          </button>
                        </td>
                        <td><strong>{trip.departureTime}</strong></td>
                        <td>
                          <div className="load-cell">
                            <span>{trip.occupiedSeats} / {trip.totalSeats} ({load}%)</span>
                            <div className="load-mini-bar" aria-hidden="true">
                              <div className="load-mini-fill" style={{ width: `${load}%` }} />
                            </div>
                          </div>
                        </td>
                        <td>
                          <span className={`status-badge status-badge--${status.className}`}>
                            {status.label}
                          </span>
                        </td>
                        <td className="trip-action">
                          {trip.status === "scheduled" && trip.busNumber !== "Ожидает назначения" && (
                            <button type="button" className="btn btn--secondary btn--sm" disabled={busy}
                              aria-label={"Начать рейс №" + trip.id}
                              onClick={() => void runAction("trips/" + trip.id + "/start", "Рейс №" + trip.id + " вышел на линию.")}>
                              Начать рейс
                            </button>
                          )}
                          {trip.status === "in_progress" && (
                            <button type="button" className="btn btn--secondary btn--sm" disabled={busy}
                              aria-label={"Завершить рейс №" + trip.id}
                              onClick={() => void runAction("trips/" + trip.id + "/finish", "Рейс №" + trip.id + " завершён.")}>
                              Завершить рейс
                            </button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>

          {section === "trips" && activeTrip && (
            <section className="console-itinerary" aria-labelledby="itinerary-heading">
              <h2 id="itinerary-heading">Остановки рейса №{activeTrip.id}</h2>
              <p>{activeTrip.route} · {activeTrip.departureTime}. Посадки и высадки по бронированиям.</p>
              {activeTrip.status === "scheduled" && <div className="account-actions">
                <label className="form-field">
                  <span>Автобус для рейса</span>
                  <select value={selectedVehicle} onChange={(event) => setSelectedVehicle(event.target.value)}>
                    <option value="">Выберите автобус</option>
                    {vehicles.map((vehicle) => <option key={vehicle.id} value={vehicle.id} disabled={!vehicle.available}>
                      {vehicle.plate} · {vehicle.capacity} мест{vehicle.available ? "" : " · недоступен"}
                    </option>)}
                  </select>
                </label>
                <button type="button" className="btn btn--secondary" disabled={busy || !selectedVehicle} onClick={async () => {
                  setBusy(true); setError("");
                  try {
                    await requestBookingApi("/dispatcher/assign", {
                      method: "POST", headers: { "Content-Type": "application/json" },
                      body: JSON.stringify({ trip_id: activeTrip.id, vehicle_id: Number(selectedVehicle) }),
                    });
                    setNotice("Автобус назначен."); setRevision((value) => value + 1);
                  } catch (cause) { setError(cause instanceof Error ? cause.message : "Не удалось назначить автобус."); }
                  finally { setBusy(false); }
                }}>Назначить выбранный автобус</button>
                {vehicleError && <p role="alert">{vehicleError}</p>}
              </div>}
              {mapRoute && (
                <Suspense fallback={<p>Загружаем карту рейса…</p>}>
                  <ServiceMap route={mapRoute} embedded />
                </Suspense>
              )}
              {activeTrip.stops?.length ? (
                <div className="table-responsive" role="region" aria-label="Остановки рейса" tabIndex={0}>
                  <table className="trips-table">
                    <thead>
                      <tr><th>Остановка</th><th>Время</th><th>Садятся</th><th>Выходят</th><th>Свободно после остановки</th></tr>
                    </thead>
                    <tbody>
                      {activeTrip.stops.map((stop) => (
                        <tr key={stop.sequence}>
                          <td>{stop.name}</td><td>{stop.time}</td><td>{stop.boarding}</td>
                          <td>{stop.alighting}</td><td>{stop.availableAfterStop ?? "Конечная"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : <p>Для этого рейса список остановок недоступен.</p>}
            </section>
          )}

          <section hidden={section !== "bookings"} className="dispatcher-section" id="shift-bookings" aria-labelledby="bookings-heading">
            <div className="table-card__header">
              <div>
                <h2 id="bookings-heading">Бронирования смены</h2>
                <p>Предзаказы на рейсы выбранной даты. Время московское.</p>
              </div>
              <button className="btn btn--secondary" type="button" onClick={() => {
                setDemoOrders(listStoredDemoOrders());
                setError("");
                setRevision((value) => value + 1);
              }}>Обновить</button>
            </div>
            {shift ? <ShiftBookings items={shift.bookings ?? []} /> : <p>{loadError || "Загружаем предзаказы…"}</p>}
            <details>
              <summary>Демозаказы в этом браузере ({demoBookings.length})</summary>
              <p>Поездки «Поехать сейчас» и предзаказы вне расписания. Сохраняются в этом браузере и учитываются в аналитике отдельно от рейсов.</p>
              <ShiftBookings items={demoBookings} demo />
            </details>
          </section>

          <section hidden={section !== "boarding"} className="dispatcher-section console-boarding" aria-labelledby="boarding-heading">
            <h2 id="boarding-heading">Посадка, неявки и проверка QR</h2>
            <div className="account-actions">
              <label className="form-field">
                <span>Номер предзаказа</span>
                <input type="number" min="1" value={orderId} onChange={(event) => setOrderId(event.target.value)} />
              </label>
              <button type="button" className="btn btn--primary" disabled={busy || !(Number(orderId) > 0)}
                onClick={() => void runAction("preorders/" + Number(orderId) + "/board", "Посадка отмечена.")}>
                Отметить посадку
              </button>
              <button type="button" className="btn btn--secondary" disabled={busy || !(Number(orderId) > 0)}
                onClick={() => void runAction("preorders/" + Number(orderId) + "/no-show", "Неявка отмечена.")}>
                Отметить неявку
              </button>
            </div>
            <BoardingCheck />
          </section>
        </div>
      </div>
    </main>
  );
}
