from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased, selectinload

from algorithm import grouping, scheduling
from app.models import Preorder, Stop, Trip, TripStop, Vehicle
from app.services.trips import moscow_now, trip_occupancy

DEFAULT_DURATION = timedelta(minutes=40)


def update_booking_groups(db: Session, trip: Trip) -> None:
    origin, destination = aliased(Stop), aliased(Stop)
    rows = db.execute(
        select(Preorder, origin, destination)
        .join(origin, origin.id == Preorder.from_stop_id)
        .join(destination, destination.id == Preorder.to_stop_id)
        .where(Preorder.trip_id == trip.id, Preorder.status.in_(("pending", "confirmed")))
        .order_by(Preorder.departure_time, Preorder.id)
    )
    bookings = [
        grouping.Preorder(
            str(order.id), grouping.Stop(str(start.id), start.latitude, start.longitude),
            grouping.Stop(str(end.id), end.latitude, end.longitude),
            order.departure_time, order.seats_count,
        )
        for order, start, end in rows
    ]
    if trip.generated_from_requests:
        trip.booking_groups = [[int(order.id) for order in bookings]] if bookings else []
        return
    groups = grouping.build_trips_greedy(bookings, grouping.Params(), trip.total_seats)
    trip.booking_groups = [[int(order.id) for order in group.orders] for group in groups]


def trip_end(trip: Trip) -> datetime:
    return trip.actual_arrival_time or trip.arrival_time or trip.departure_time + DEFAULT_DURATION


def assign_pending_trips(db: Session, on_date: date):
    start = datetime.combine(on_date, time.min)
    end = start + timedelta(days=1)
    now = moscow_now()
    vehicles = db.scalars(
        select(Vehicle).where(Vehicle.status == "active").order_by(Vehicle.id).with_for_update()
    ).all()
    pending = db.scalars(select(Trip).where(
        Trip.status == "scheduled", Trip.vehicle_id.is_(None),
        Trip.departure_time >= max(start, now), Trip.departure_time < end,
    ).order_by(Trip.id).with_for_update()).all()
    assigned_trips = db.scalars(select(Trip).where(
        Trip.vehicle_id.is_not(None), Trip.status != "cancelled",
        Trip.departure_time < end + timedelta(minutes=15),
    )).all()
    busy = defaultdict(list)
    for trip in assigned_trips:
        effective_end = max(trip_end(trip), now) if trip.status == "in_progress" else trip_end(trip)
        if effective_end >= start - timedelta(minutes=15):
            busy[trip.vehicle_id].append((trip.actual_departure_time or trip.departure_time, effective_end))
    fleet = [scheduling.Vehicle(str(vehicle.id), vehicle.capacity, busy[vehicle.id]) for vehicle in vehicles]
    jobs = [
        scheduling.TripRequest(str(trip.id), trip.departure_time, trip.total_seats)
        for trip in pending
    ]
    assignments = scheduling.assign_vehicles(
        jobs, fleet, durations={str(trip.id): trip_end(trip) - trip.departure_time for trip in pending},
    )
    for trip in pending:
        update_booking_groups(db, trip)
        assigned = assignments[str(trip.id)]
        if assigned is not None:
            trip.vehicle_id = int(assigned)
    db.commit()
    return [{"trip_id": int(trip_id), "vehicle_id": int(vehicle_id) if vehicle_id else None}
            for trip_id, vehicle_id in assignments.items()]


def shift_data(db: Session, day: date) -> dict:
    start = datetime.combine(day, time.min)
    end = start + timedelta(days=1)
    rows = db.execute(
        select(Trip, Vehicle.plate_number, Stop.zone)
        .outerjoin(Vehicle, Vehicle.id == Trip.vehicle_id)
        .outerjoin(Stop, Stop.id == Trip.origin_stop_id)
        .where(Trip.departure_time >= start, Trip.departure_time < end)
        .options(selectinload(Trip.trip_stops).joinedload(TripStop.stop))
        .order_by(Trip.departure_time, Trip.id)
    ).all()
    orders = db.scalars(
        select(Preorder).join(Trip, Preorder.trip_id == Trip.id)
        .where(Trip.departure_time >= start, Trip.departure_time < end)
        .order_by(Preorder.created_at.desc(), Preorder.id.desc())
    ).all()
    hours = Counter(order.departure_time.hour for order in orders if order.status in ("pending", "confirmed"))
    cancelled = [order for order in orders if order.status == "cancelled"]
    refunds = sum(1 for order in cancelled if order.refund_amount and order.refund_amount > 0)
    active_by_trip = defaultdict(list)
    boarded_orders = defaultdict(list)
    boarded_by_trip = Counter()
    for order in orders:
        if order.status in ("pending", "confirmed"):
            active_by_trip[order.trip_id].append(order)
        if order.boarded_at:
            boarded_orders[order.trip_id].append(order)
            boarded_by_trip[order.trip_id] += order.seats_count
    zones = defaultdict(lambda: {"total": 0, "reserved": 0, "actual_seats": 0, "boarded": 0, "vehicles": set()})
    trips = []
    for trip, plate, zone in rows:
        zone = zone or "Без зоны"
        stops, _, boardings, alightings, legs = trip_occupancy(trip, active_by_trip[trip.id])
        reserved = max(legs)
        itinerary = [
            {
                "sequence": stop.stop_sequence,
                "stopId": stop.stop_id,
                "name": stop.stop.name,
                "time": stop.departure_time.strftime("%H:%M"),
                "boarding": boardings[i],
                "alighting": alightings[i],
                "availableAfterStop": max(0, trip.total_seats - legs[i]) if i < len(stops) - 1 else None,
            }
            for i, stop in enumerate(stops)
        ]
        trips.append({
            "id": trip.id, "busNumber": plate or "Ожидает назначения", "zone": zone,
            "route": f"{trip.departure_point} → {trip.destination_point}",
            "departureTime": trip.departure_time.strftime("%H:%M"),
            "totalSeats": trip.total_seats, "occupiedSeats": reserved, "status": trip.status,
            "groups": len(trip.booking_groups),
            "stops": itinerary,
        })
        if trip.status == "cancelled":
            continue
        load = zones[zone]
        load["total"] += trip.total_seats
        load["reserved"] += reserved
        if trip.status == "completed":
            load["actual_seats"] += trip.total_seats
            load["boarded"] += max(trip_occupancy(trip, boarded_orders[trip.id])[4])
        if trip.vehicle_id:
            load["vehicles"].add(trip.vehicle_id)

    def percent(part, total):
        return round(100 * part / total) if total else 0

    peak_boarded = sum(z["boarded"] for z in zones.values())
    actual_capacity = sum(z["actual_seats"] for z in zones.values())
    completed = {trip.id for trip, _, _ in rows if trip.status == "completed"}
    completed_reservations = [o for o in orders if o.trip_id in completed and o.status == "confirmed"]
    boarded_seats = sum(boarded_by_trip[trip_id] for trip_id in completed)
    reserved_seats = sum(o.seats_count for o in completed_reservations)
    no_shows = [o for o in completed_reservations if o.no_show_at is not None]
    od = Counter((o.departure_point, o.destination_point) for o in orders)
    lead_minutes = [(o.departure_time - o.created_at).total_seconds() / 60 for o in orders]
    counts = [
        ("Возврат рассчитан", refunds, "Тестовый возврат", "#22c55e"),
        ("Без возврата", sum(order.refund_amount == 0 for order in cancelled), "0 ₽", "#f59e0b"),
        ("Нет данных о возврате", sum(order.refund_amount is None for order in cancelled), "—", "#64748b"),
    ]
    delays = sorted(max(0, (order.boarded_at - order.departure_time).total_seconds() / 60)
                    for order in orders if order.boarded_at and order.status == "confirmed")
    shared_trips = sum(len(active_by_trip[trip.id]) > 1 for trip, _, _ in rows)
    available_dates = db.scalars(select(func.date(Trip.departure_time)).distinct()
                               .order_by(func.date(Trip.departure_time).desc()).limit(30)).all()
    overdue = db.scalars(select(Trip).where(
        Trip.status == "in_progress",
        Trip.departure_time < min(datetime.combine(moscow_now().date(), time.min), moscow_now() - timedelta(hours=2)),
    ).order_by(Trip.departure_time)).all()
    return {
        "unfinishedTrips": [{"id": trip.id, "date": trip.departure_time.date().isoformat(),
                             "route": trip.departure_point + " → " + trip.destination_point}
                            for trip in overdue],
        "availableDates": [day.isoformat() for day in available_dates],
        "cancellationReasons": [{"reason": reason or "Не указана", "count": count}
            for reason, count in Counter(o.cancellation_reason for o in cancelled).most_common()],
        "trips": trips,
        "bookings": [{
            "id": order.id,
            "tripId": order.trip_id,
            "route": f"{order.departure_point} → {order.destination_point}",
            "pickupTime": order.departure_time.strftime("%d.%m %H:%M"),
            "seats": order.seats_count,
            "status": "no_show" if order.no_show_at else "boarded" if order.boarded_at else order.status,
        } for order in orders],
        "kpi": {
            "totalPreorders": len(orders),
            "completedTrips": sum(trip.status == "completed" for trip, _, _ in rows),
            "cancelledTrips": len(cancelled),
            "noShowCount": sum(order.no_show_at is not None for order in orders),
            "avgFleetLoad": percent(peak_boarded, actual_capacity),
        },
        "metrics": {
            "sharedTrips": shared_trips,
            "averagePickupDelayMinutes": round(sum(delays) / len(delays), 1) if delays else None,
            "onTimeBoardingPercent": percent(sum(delay <= 5 for delay in delays), len(delays)) if delays else None,
            "cancellationRate": percent(len(cancelled), len(orders)),
            "noShowRate": percent(len(no_shows), len(completed_reservations)),
            "averagePassengersPerCompletedTrip": round(boarded_seats / len(completed), 2) if completed else None,
            "reservedSeatsOnCompletedTrips": reserved_seats,
            "boardedSeatsOnCompletedTrips": boarded_seats,
            "fulfillmentRate": percent(boarded_seats, reserved_seats),
            "noShowSeats": sum(o.seats_count for o in no_shows),
            "averageLeadTimeMinutes": round(sum(lead_minutes) / len(lead_minutes)) if lead_minutes else None,
            "originDestination": [{"from": a, "to": b, "orders": count} for (a, b), count in od.most_common()],
        },
        "demand": [{"hour": f"{hour:02d}:00", "demand": hours[hour]} for hour in range(24)],
        "zones": [{
            "zone": name, "plannedPercent": percent(z["reserved"], z["total"]),
            "actualPercent": percent(z["boarded"], z["actual_seats"]),
            "activeVehicles": len(z["vehicles"]), "totalSeats": z["total"], "occupiedSeats": z["reserved"],
        } for name, z in zones.items()],
        "cancellations": [{
            "timing": label, "count": count, "percentage": percent(count, len(cancelled)),
            "refundPolicy": policy, "color": color,
        } for label, count, policy, color in counts],
    }
