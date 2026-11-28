from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.services.auth import require_staff
from app.models import Preorder, Trip, Vehicle
from app.schemas.preorder import PreorderResponse
from app.schemas.trip import TripResponse
from app.services.operations import assign_pending_trips, shift_data
from app.services.trips import moscow_now

router = APIRouter(prefix="/api/v1/dispatcher", tags=["Диспетчерская"], dependencies=[Depends(require_staff)])


@router.get("/shift")
def get_shift(on_date: date | None = Query(None), db: Session = Depends(get_db)):
    return shift_data(db, on_date or moscow_now().date())


@router.post("/plan")
def plan_shift(on_date: date | None = Query(None), db: Session = Depends(get_db)):
    return {"assignments": assign_pending_trips(db, on_date or moscow_now().date())}


@router.post("/trips/{trip_id}/{action}", response_model=TripResponse)
def record_trip(trip_id: int, action: Literal["start", "finish"], db: Session = Depends(get_db)):
    trip = db.get(Trip, trip_id)
    if trip is None:
        raise HTTPException(404, "Рейс не найден")
    vehicle = db.get(Vehicle, trip.vehicle_id, with_for_update=True) if action == "start" and trip.vehicle_id else None
    trip = db.get(Trip, trip_id, with_for_update=True, populate_existing=True)
    now = moscow_now()
    if action == "start" and trip.status == "scheduled" and vehicle and trip.vehicle_id == vehicle.id:
        another_trip = db.scalar(select(Trip.id).where(
            Trip.vehicle_id == vehicle.id, Trip.status == "in_progress", Trip.id != trip.id,
        ).limit(1))
        if vehicle.status != "active" or another_trip is not None:
            raise HTTPException(409, "Автобус недоступен")
        if now < trip.departure_time - timedelta(minutes=15):
            raise HTTPException(409, "Начать рейс можно за 15 минут до времени отправления")
        trip.actual_departure_time = now
        trip.status = "in_progress"
    elif action == "finish" and trip.status == "in_progress":
        trip.actual_arrival_time = now
        trip.status = "completed"
    else:
        raise HTTPException(409, "Действие недоступно для этого рейса")
    db.commit()
    return trip


@router.post("/preorders/{order_id}/{action}", response_model=PreorderResponse)
def record_passenger(order_id: int, action: Literal["board", "no-show"], db: Session = Depends(get_db)):
    order = db.get(Preorder, order_id, with_for_update=True)
    if order is None:
        raise HTTPException(404, "Предзаказ не найден")
    trip = db.get(Trip, order.trip_id, with_for_update=True) if order.trip_id else None
    if trip is None or trip.status != "in_progress" or order.status != "confirmed":
        raise HTTPException(409, "Отметка доступна для оплаченного предзаказа в рейсе на линии")
    if order.boarded_at or order.no_show_at:
        raise HTTPException(409, "Посадка или неявка уже отмечена")
    now = moscow_now()
    if action == "no-show":
        if now < max(order.departure_time, trip.actual_departure_time or order.departure_time) + timedelta(minutes=2):
            raise HTTPException(409, "Отметить неявку можно через две минуты после времени посадки")
        order.no_show_at = now
    else:
        order.boarded_at = now
    db.commit()
    return order


from pydantic import BaseModel, Field


class TicketCheck(BaseModel):
    code: str = Field(min_length=10, max_length=64)


@router.post("/tickets/board", response_model=PreorderResponse)
def board_ticket(data: TicketCheck, db: Session = Depends(get_db)):
    order = db.scalar(select(Preorder).where(Preorder.ticket_code == data.code))
    if order is None:
        raise HTTPException(404, "Билет не найден")
    return record_passenger(order.id, "board", db)


class VehicleAssignment(BaseModel):
    trip_id: int = Field(gt=0)
    vehicle_id: int = Field(gt=0)


def available_vehicles(db, trip):
    from app.services.ride_planning import vehicle_free
    from app.services.trips import active_trip_orders, trip_occupancy
    trips = db.scalars(select(Trip).where(Trip.status.in_(("scheduled", "in_progress")))).all()
    orders = active_trip_orders(db, [trip.id])[trip.id]
    occupied = max(trip_occupancy(trip, orders)[4])
    result = []
    for vehicle in db.scalars(select(Vehicle).order_by(Vehicle.capacity, Vehicle.id)).all():
        free = vehicle.status == "active" and vehicle.capacity >= occupied
        if free and trip.trip_stops:
            free = vehicle_free(vehicle, trips, trip.departure_time,
                                trip.arrival_time or trip.departure_time + timedelta(minutes=40),
                                trip.trip_stops[0].stop, trip.trip_stops[-1].stop, trip.id)
        elif free:
            from algorithm.scheduling import Vehicle as FleetVehicle, is_free
            busy = [(t.departure_time, t.arrival_time or t.departure_time + timedelta(minutes=40))
                    for t in trips if t.vehicle_id == vehicle.id and t.id != trip.id]
            free = is_free(FleetVehicle(str(vehicle.id), vehicle.capacity, busy), trip.departure_time,
                           trip.arrival_time or trip.departure_time + timedelta(minutes=40),
                           timedelta(minutes=15))
        result.append({"id": vehicle.id, "plate": vehicle.plate_number,
                       "capacity": vehicle.capacity, "available": free})
    return result


@router.get("/vehicles")
def list_vehicles(trip_id: int, db: Session = Depends(get_db)):
    trip = db.get(Trip, trip_id)
    if trip is None:
        raise HTTPException(404, "Рейс не найден")
    return available_vehicles(db, trip)


@router.post("/assign", response_model=TripResponse)
def assign_vehicle(data: VehicleAssignment, db: Session = Depends(get_db)):
    from sqlalchemy import text
    from app.services.trips import active_trip_orders, segment_available_seats
    db.execute(text("SELECT pg_advisory_xact_lock(724183)"))
    db.scalars(select(Vehicle).order_by(Vehicle.id).with_for_update()).all()
    trip = db.get(Trip, data.trip_id, with_for_update=True)
    if trip is None:
        raise HTTPException(404, "Рейс не найден")
    if trip.status != "scheduled":
        raise HTTPException(409, "Изменить автобус можно до начала рейса")
    available = next((v for v in available_vehicles(db, trip) if v["id"] == data.vehicle_id), None)
    if available is None or not available["available"]:
        raise HTTPException(409, "Автобус занят, недоступен или не вмещает пассажиров")
    trip.vehicle_id = data.vehicle_id
    trip.total_seats = available["capacity"]
    trip.available_seats = segment_available_seats(trip, active_trip_orders(db, [trip.id])[trip.id])
    db.commit()
    db.refresh(trip)
    return trip
