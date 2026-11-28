"""Планирование совместных поездок с сохранением уже обещанного времени остановок."""
import json
import math
import os
import secrets
from datetime import timedelta
from functools import lru_cache
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.orm import Session, selectinload

from algorithm.grouping import Stop as GeoStop, angle_diff, bearing_deg, haversine_m
from app.models import Preorder, Stop, Trip, TripStop, Vehicle
from app.services.fare import FARE_PER_PASSENGER
from app.services.trips import active_trip_orders, moscow_now, segment_available_seats, validate_booking_window

SPEED_KMH = 25
DWELL = timedelta(minutes=1)
PICKUP_WINDOW = timedelta(minutes=10)
ROOT = Path(__file__).resolve().parents[3]


@lru_cache(maxsize=1)
def coverage():
    zones = json.loads((ROOT / "data/zones_boundaries.json").read_text(encoding="utf-8"))
    return [json.loads((ROOT / "data/tinao_service_boundary.json").read_text(encoding="utf-8"))["geometry"],
            zones["skolkovo"]["geometry"]]


def in_ring(ring, lon, lat):
    inside = False
    for a, b in zip(ring, ring[-1:] + ring[:-1]):
        if (a[1] > lat) != (b[1] > lat):
            cross = a[0] + (b[0] - a[0]) * (lat - a[1]) / (b[1] - a[1])
            if lon < cross:
                inside = not inside
    return inside


def zone_for(lon, lat):
    for name, geometry in zip(("НАО", "Сколково"), coverage()):
        polygons = [geometry["coordinates"]] if geometry["type"] == "Polygon" else geometry["coordinates"]
        if any(in_ring(rings[0], lon, lat) and
               not any(in_ring(hole, lon, lat) for hole in rings[1:]) for rings in polygons):
            return name
    return None


def geo(stop):
    return GeoStop(str(stop.id), stop.latitude, stop.longitude)


def distance(a, b):
    return haversine_m(geo(a), geo(b))


@lru_cache(maxsize=256)
def road_route(coordinates):
    base = os.getenv("ROUTING_API_URL", "https://routing.openstreetmap.de/routed-car/route/v1/driving/")
    path = ";".join(f"{lon:.6f},{lat:.6f}" for lon, lat in coordinates)
    try:
        with urlopen(base + path + "?overview=full&geometries=geojson", timeout=7) as response:
            data = json.load(response)
    except (URLError, TimeoutError, ValueError, OSError) as exc:
        raise HTTPException(503, "Сервис дорог временно недоступен. Повторите поиск.") from exc
    if data.get("code") != "Ok" or not data.get("routes"):
        raise HTTPException(409, "Для выбранных точек дорожный маршрут не найден")
    return data


def travel_times(stops):
    result = road_route(tuple((s.longitude, s.latitude) for s in stops))
    return [timedelta(seconds=max(30, leg["distance"] / (SPEED_KMH / 3.6)))
            for leg in result["routes"][0]["legs"]]


def resolve_point(db, point, temporary_id):
    if point.stop_id:
        stop = db.get(Stop, point.stop_id)
        if stop is None or not stop.service_active:
            raise HTTPException(422, "Эта остановка недоступна для заказа")
        return stop
    zone = zone_for(point.longitude, point.latitude)
    if zone is None:
        raise HTTPException(422, "Выберите адрес внутри зоны обслуживания")
    return Stop(id=temporary_id, name=point.label, latitude=point.latitude,
                longitude=point.longitude, zone=zone, service_active=False)


def normalized_endpoints(db, data):
    start, end = resolve_point(db, data.origin, -1), resolve_point(db, data.destination, -2)
    if start.id == end.id or distance(start, end) < 50:
        raise HTTPException(422, "Выберите разные точки посадки и высадки")
    start_zone = start.zone or zone_for(start.longitude, start.latitude)
    end_zone = end.zone or zone_for(end.longitude, end.latitude)
    if (start_zone == "Сколково") != (end_zone == "Сколково"):
        raise HTTPException(422, "Поездки между ТиНАО и Сколково недоступны")
    route = road_route(((start.longitude, start.latitude), (end.longitude, end.latitude)))
    for point, stop, waypoint in zip((data.origin, data.destination), (start, end), route["waypoints"]):
        if point.stop_id:
            continue
        lon, lat = waypoint["location"]
        if waypoint["distance"] > 200 or zone_for(lon, lat) is None:
            raise HTTPException(422, "Выберите место у дороги внутри зоны обслуживания")
        stop.longitude, stop.latitude = lon, lat
    endpoints = [start, end]
    for i, stop in enumerate(endpoints):
        if stop.id not in (-1, -2):
            continue
        neighbors = db.scalars(select(Stop).where(
            Stop.id < -10,
            Stop.latitude.between(stop.latitude - .0002, stop.latitude + .0002),
            Stop.longitude.between(stop.longitude - .0004, stop.longitude + .0004),
        )).all()
        closest = min(neighbors, key=lambda candidate: distance(stop, candidate), default=None)
        if closest is not None and distance(stop, closest) <= 20:
            endpoints[i] = closest
    return tuple(endpoints)


def requested_departure(data, direct_time):
    now = moscow_now()
    if data.mode == "now":
        return now + timedelta(minutes=5)
    requested = data.departure_time
    if requested is None:
        raise HTTPException(422, "Укажите время поездки")
    if requested.tzinfo:
        from app.services.trips import MOSCOW_TIME
        requested = requested.astimezone(MOSCOW_TIME).replace(tzinfo=None)
    if data.time_mode == "arrival":
        requested -= direct_time + timedelta(minutes=3)
    validate_booking_window(requested, now)
    return requested


def sequences(existing, start, end):
    """Вставляем только новые остановки, сохраняя порядок существующих."""
    if start.id in [s.id for s in existing]:
        starts = [existing]
    else:
        starts = [existing[:i] + [start] + existing[i:] for i in range(len(existing) + 1)]
    for seq in starts:
        if end.id in [s.id for s in seq]:
            candidates = [seq]
        else:
            candidates = [seq[:j] + [end] + seq[j:] for j in range(len(seq) + 1)]
        for route in candidates:
            if route.index(start) < route.index(end):
                yield route


def timetable(route, durations, fixed, requested, start_id, end_id, arrive_by=None):
    clock = min([requested, *fixed.values()])
    times = []
    for i, stop in enumerate(route):
        if i:
            clock = times[-1] + DWELL + durations[i - 1]
        if stop.id in fixed:
            if clock > fixed[stop.id] + timedelta(seconds=1):
                return None
            clock = fixed[stop.id]
        if stop.id == start_id:
            if stop.id in fixed and fixed[stop.id] < requested:
                return None
            clock = max(clock, requested)
            if clock > requested + PICKUP_WINDOW:
                return None
        times.append(clock)
    a = next(i for i, s in enumerate(route) if s.id == start_id)
    b = next(i for i, s in enumerate(route) if s.id == end_id)
    if arrive_by and times[b] > arrive_by:
        return None
    return times, a, b


def vehicle_free(vehicle, trips, start_time, end_time, first, last, exclude=None):
    for trip in trips:
        if trip.id == exclude or trip.vehicle_id != vehicle.id or trip.status == "cancelled":
            continue
        finish = trip.actual_arrival_time or trip.arrival_time or trip.departure_time + timedelta(minutes=40)
        if trip.status == "in_progress":
            finish = max(finish, moscow_now())
        if start_time < finish + timedelta(minutes=15) and trip.departure_time < end_time + timedelta(minutes=15):
            return False
        if not trip.trip_stops:
            continue
        if finish <= start_time:
            transfer = travel_times([trip.trip_stops[-1].stop, first])[0]
            if finish + transfer + timedelta(minutes=15) > start_time:
                return False
        elif end_time <= trip.departure_time:
            transfer = travel_times([last, trip.trip_stops[0].stop])[0]
            if end_time + transfer + timedelta(minutes=15) > trip.departure_time:
                return False
    return True


def planned_occupancy(route, orders):
    positions = {stop.id: i for i, stop in enumerate(route)}
    legs = [0] * len(route)
    for order in orders:
        start = positions.get(order.from_stop_id, 0)
        end = positions.get(order.to_stop_id, len(route) - 1)
        for i in range(start, end):
            legs[i] += order.seats_count
    return legs


def plan_ride(db: Session, data):
    start, end = normalized_endpoints(db, data)
    direct_time = travel_times([start, end])[0]
    requested = requested_departure(data, direct_time)
    arrive_by = None
    if data.time_mode == "arrival" and data.departure_time:
        from app.services.trips import MOSCOW_TIME
        arrive_by = data.departure_time
        if arrive_by.tzinfo:
            arrive_by = arrive_by.astimezone(MOSCOW_TIME).replace(tzinfo=None)
    vehicles = db.scalars(select(Vehicle).where(Vehicle.status == "active").order_by(Vehicle.capacity, Vehicle.id)).all()
    if not vehicles:
        raise HTTPException(409, "Нет доступного транспорта на выбранное время")
    trips = db.scalars(select(Trip).where(
        Trip.status.in_(("scheduled", "in_progress")),
    ).options(selectinload(Trip.trip_stops).joinedload(TripStop.stop)).order_by(Trip.id)).all()
    vehicle_by_id = {v.id: v for v in vehicles}
    orders = active_trip_orders(db, [t.id for t in trips])
    bearing = bearing_deg(geo(start), geo(end))
    for trip in trips:
        if (trip.status != "scheduled" or trip.vehicle_id not in vehicle_by_id or
                abs(trip.departure_time - requested) > timedelta(minutes=15) or not trip.trip_stops):
            continue
        existing = [s.stop for s in trip.trip_stops]
        if angle_diff(bearing, bearing_deg(geo(existing[0]), geo(existing[-1]))) > 45:
            continue
        fixed = {s.stop_id: s.departure_time for s in trip.trip_stops}
        options = sorted(sequences(existing, start, end),
                         key=lambda seq: sum(distance(a, b) for a, b in zip(seq, seq[1:])))
        for route in options[:4]:
            if len(route) > 16:
                continue
            durations = travel_times(route)
            result = timetable(route, durations, fixed, requested, start.id, end.id, arrive_by)
            if result is None:
                continue
            times, a, b = result
            if times[b] - times[a] > direct_time * 1.5 + timedelta(minutes=3):
                continue
            legs = planned_occupancy(route, orders[trip.id])
            if max(legs[a:b], default=0) + data.seats_count > trip.total_seats:
                continue
            if data.mode == "scheduled":
                validate_booking_window(times[a], moscow_now())
            vehicle = vehicle_by_id[trip.vehicle_id]
            if vehicle_free(vehicle, trips, times[0], times[-1], route[0], route[-1], trip.id):
                return trip, vehicle, route, times, a, b
    new_departure = requested + timedelta(minutes=7) if data.mode == "now" else requested
    times = [new_departure, new_departure + direct_time + timedelta(minutes=3)]
    if arrive_by and times[-1] > arrive_by:
        raise HTTPException(409, "Не удаётся прибыть к выбранному времени")
    vehicle = next((v for v in vehicles if v.capacity >= data.seats_count and
                    vehicle_free(v, trips, times[0], times[-1], start, end)), None)
    if vehicle is None:
        raise HTTPException(409, "Нет доступного транспорта на выбранное время")
    return None, vehicle, [start, end], times, 0, 1


def quote_ride(db, data):
    trip, vehicle, route, times, a, b = plan_ride(db, data)
    route_data = road_route(tuple((s.longitude, s.latitude) for s in route))
    orders = active_trip_orders(db, [trip.id])[trip.id] if trip else []
    legs = planned_occupancy(route, orders)
    return {
        "geometry": route_data["routes"][0].get("geometry"),
        "shared": trip is not None, "vehicle": vehicle.plate_number,
        "departure_time": times[a].isoformat() + "+03:00",
        "arrival_time": times[b].isoformat() + "+03:00",
        "ride_minutes": math.ceil((times[b] - times[a]).total_seconds() / 60),
        "price_per_seat": float(FARE_PER_PASSENGER),
        "total_price": float(FARE_PER_PASSENGER * data.seats_count),
        "available_seats": (trip.total_seats if trip else vehicle.capacity) - max(legs[a:b], default=0),
        "stops": [{"name": s.name if s.id in (route[a].id, route[b].id) or s.id > 0 else "Попутная остановка",
                   "latitude": s.latitude, "longitude": s.longitude,
                   "time": t.isoformat() + "+03:00"} for s, t in zip(route, times)],
    }


def book_ride(db, data, user):
    # Все назначения используют эту блокировку, чтобы две заявки не заняли один автобус.
    db.execute(text("SELECT pg_advisory_xact_lock(724183)"))
    previous = db.scalar(select(Preorder).where(
        Preorder.user_id == user.id, Preorder.booking_key == str(data.booking_key),
    ))
    if previous:
        return previous
    db.scalars(select(Vehicle).where(Vehicle.status == "active").order_by(Vehicle.id).with_for_update()).all()
    trip, vehicle, route, times, a, b = plan_ride(db, data)
    if trip is not None:
        db.refresh(trip, with_for_update=True)
        # Блокировка рейса защищает от обычного бронирования участка.
        current_orders = active_trip_orders(db, [trip.id])[trip.id]
        if max(planned_occupancy(route, current_orders)[a:b], default=0) + data.seats_count > trip.total_seats:
            # Повторная проверка выбранного участка при одновременном бронировании.
            raise HTTPException(409, "Доступность мест изменилась. Повторите поиск")
    for stop in route:
        if stop.id in (-1, -2):
            stop.id = -secrets.randbelow(9_000_000_000_000) - 10
            db.add(stop)
    db.flush()
    if trip is None:
        trip = Trip(total_seats=vehicle.capacity, available_seats=vehicle.capacity,
                    vehicle_id=vehicle.id, status="scheduled", booking_groups=[], generated_from_requests=True)
        db.add(trip)
    else:
        # Сохраняем обещанные времена всех старых остановок, меняем только последовательность.
        trip.trip_stops.clear()
        db.flush()
    trip.departure_point, trip.destination_point = route[0].name, route[-1].name
    trip.origin_stop_id, trip.destination_stop_id = route[0].id, route[-1].id
    trip.departure_time, trip.arrival_time = times[0], times[-1]
    trip.trip_stops = [TripStop(stop_id=s.id, stop_sequence=i+1, arrival_time=t, departure_time=t,
                                fare_from_start=0) for i, (s, t) in enumerate(zip(route, times))]
    db.flush()
    order = Preorder(user_id=user.id, trip_id=trip.id, from_stop_id=route[a].id, to_stop_id=route[b].id,
                     departure_point=route[a].name, destination_point=route[b].name,
                     departure_time=times[a], arrival_time=times[b], seats_count=data.seats_count,
                     price_per_seat=FARE_PER_PASSENGER, status="pending", created_at=moscow_now(),
                     booking_key=str(data.booking_key))
    db.add(order)
    db.flush()
    all_orders = active_trip_orders(db, [trip.id])[trip.id]
    trip.available_seats = segment_available_seats(trip, all_orders)
    trip.booking_groups = [[o.id for o in all_orders]]
    db.commit()
    db.refresh(order)
    return order
