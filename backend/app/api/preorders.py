import secrets
from decimal import Decimal

from fastapi import APIRouter, Body, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from algorithm.refund import passenger_refund
from app.api.payments import create_payment, confirm_payment
from app.database import get_db
from app.models import Payment, Preorder, Trip, User
from app.services.auth import get_current_user, check_owner
from app.schemas.payment import PaymentCreate, PaymentResponse
from app.schemas.preorder import CancellationRequest, PreorderCreate, PreorderResponse
from app.services.fare import FARE_PER_PASSENGER
from app.services.operations import update_booking_groups
from app.services.trips import (
    TripServiceError, active_trip_orders, get_booking_segment, moscow_now,
    segment_available_seats, validate_booking_window,
)

router = APIRouter(prefix="/api/v1/preorders", tags=["Бронирования"])
my_router = APIRouter(prefix="/api/v1/my", tags=["Мои бронирования"])


@router.post("", response_model=PreorderResponse, status_code=status.HTTP_201_CREATED)
def create_preorder(preorder_data: PreorderCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_owner(user, preorder_data.user_id or user.id)
    trip = db.get(Trip, preorder_data.trip_id, with_for_update=True)
    if trip is None:
        raise HTTPException(404, "Рейс не найден")
    if trip.status not in ("scheduled", "in_progress"):
        raise HTTPException(409, "Рейс недоступен для бронирования")

    origin_id, destination_id = preorder_data.from_stop_id, preorder_data.to_stop_id
    if (origin_id is None) != (destination_id is None):
        raise HTTPException(422, "Укажите обе остановки выбранного участка")
    if origin_id is None:
        origin_id, destination_id = trip.origin_stop_id, trip.destination_stop_id

    departure_point, destination_point, departure_time = (
        trip.departure_point, trip.destination_point, trip.departure_time
    )
    now = moscow_now()
    try:
        if origin_id is not None and destination_id is not None:
            start, end = get_booking_segment(db, trip.id, origin_id, destination_id)
            departure_point, destination_point, departure_time = start.stop.name, end.stop.name, start.departure_time
        validate_booking_window(departure_time, now)
    except TripServiceError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc

    orders = active_trip_orders(db, [trip.id])[trip.id]
    if segment_available_seats(trip, orders, origin_id, destination_id) < preorder_data.seats_count:
        raise HTTPException(409, "Недостаточно свободных мест")

    preorder = Preorder(
        user_id=preorder_data.user_id or user.id, trip_id=trip.id, seats_count=preorder_data.seats_count,
        from_stop_id=origin_id, to_stop_id=destination_id,
        departure_point=departure_point, destination_point=destination_point, departure_time=departure_time,
        arrival_time=end.arrival_time if origin_id is not None else trip.arrival_time,
        price_per_seat=FARE_PER_PASSENGER, status="pending", created_at=now,
    )
    db.add(preorder)
    db.flush()
    trip.available_seats = segment_available_seats(trip, [*orders, preorder])
    update_booking_groups(db, trip)
    db.commit()
    db.refresh(preorder)
    return preorder


@router.post("/{preorder_id}/pay", response_model=PaymentResponse, status_code=201, deprecated=True)
def pay_preorder(preorder_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    payment = create_payment(PaymentCreate(preorder_id=preorder_id), db, user)
    return confirm_payment(payment.id, db, user)


@router.get("/{preorder_id}", response_model=PreorderResponse)
def get_preorder(preorder_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    preorder = db.get(Preorder, preorder_id)
    if preorder is None:
        raise HTTPException(404, "Бронирование не найдено")
    check_owner(user, preorder.user_id)
    return preorder


@router.post("/{preorder_id}/cancel", response_model=PreorderResponse)
def cancel_preorder(preorder_id: int, data: CancellationRequest | None = Body(None), db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    preorder = db.get(Preorder, preorder_id, with_for_update=True)
    if preorder is None:
        raise HTTPException(404, "Бронирование не найдено")
    check_owner(user, preorder.user_id)
    if preorder.status == "cancelled":
        return preorder
    now = moscow_now()
    if (preorder.status not in ("pending", "confirmed") or now >= preorder.departure_time
            or preorder.boarded_at or preorder.no_show_at):
        raise HTTPException(409, "Заказ уже нельзя отменить")

    trip = None
    if preorder.trip_id is not None:
        trip = db.get(Trip, preorder.trip_id, with_for_update=True)
        if trip is None:
            raise HTTPException(409, "Не удалось вернуть места в рейс")

    payments = db.scalars(select(Payment).where(Payment.preorder_id == preorder.id)).all()
    paid = next((payment for payment in payments if payment.status == "paid"), None)
    preorder.refund_amount = (
        passenger_refund(Decimal(str(paid.amount)), preorder.created_at, preorder.departure_time, now)
        if paid else Decimal("0.00")
    )
    if paid and preorder.refund_amount > 0:
        paid.status = "refunded"
    for payment in payments:
        if payment.status == "pending":
            payment.status = "failed"
    preorder.cancellation_reason = data.reason.strip() if data else None
    preorder.cancelled_at = now
    preorder.status = "cancelled"
    db.flush()
    if trip is not None:
        trip.available_seats = segment_available_seats(trip, active_trip_orders(db, [trip.id])[trip.id])
        update_booking_groups(db, trip)
        if trip.generated_from_requests and not active_trip_orders(db, [trip.id])[trip.id]:
            trip.status = "cancelled"
    db.commit()
    db.refresh(preorder)
    return preorder


@my_router.get("/preorders", response_model=list[PreorderResponse])
def get_my_preorders(user_id: int | None = None, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    check_owner(user, user_id or user.id)
    user_id = user_id or user.id
    orders = db.scalars(select(Preorder).where(Preorder.user_id == user_id).order_by(Preorder.created_at.desc()).with_for_update()).all()
    for order in orders:
        if order.status == "confirmed" and not order.ticket_code:
            order.ticket_code = "POPUTI-" + secrets.token_hex(16).upper()
    db.commit()
    return orders
