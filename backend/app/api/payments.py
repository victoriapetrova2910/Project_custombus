import os
import secrets

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Payment, Preorder, User
from app.services.auth import check_owner, get_current_user
from app.schemas.payment import PaymentCreate, PaymentResponse
from app.services.trips import moscow_now

def require_mock_payment():
    if os.getenv("PAYMENT_MODE", "mock") != "mock":
        raise HTTPException(503, "Платёжный провайдер ещё не подключён")


router = APIRouter(prefix="/api/v1/payments", tags=["Оплата"], dependencies=[Depends(require_mock_payment)])


@router.post("", response_model=PaymentResponse, status_code=201)
def create_payment(payment_data: PaymentCreate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    require_mock_payment()
    preorder = db.get(Preorder, payment_data.preorder_id, with_for_update=True)
    if preorder is None:
        raise HTTPException(404, "Бронирование не найдено")
    check_owner(user, preorder.user_id)
    if preorder.status == "cancelled" or moscow_now() >= preorder.departure_time:
        raise HTTPException(409, "Бронирование уже нельзя оплатить")
    amount = preorder.total_price
    if payment_data.amount is not None and payment_data.amount != amount:
        raise HTTPException(422, "Сумма не совпадает со стоимостью бронирования")

    existing = db.scalars(select(Payment).where(
        Payment.preorder_id == preorder.id, Payment.status.in_(("pending", "paid"))
    ).order_by(Payment.id.desc())).first()
    if existing is not None:
        return existing
    if preorder.status != "pending":
        raise HTTPException(409, "Бронирование уже оплачено")

    payment = Payment(preorder_id=preorder.id, amount=amount, status="pending", created_at=moscow_now())
    db.add(payment)
    db.commit()
    db.refresh(payment)
    return payment


@router.get("/{payment_id}", response_model=PaymentResponse)
def get_payment(payment_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    payment = db.get(Payment, payment_id)
    if payment is None:
        raise HTTPException(404, "Платёж не найден")
    check_owner(user, db.get(Preorder, payment.preorder_id).user_id)
    return payment


def locked_payment(payment_id: int, db: Session):
    preorder_id = db.scalar(select(Payment.preorder_id).where(Payment.id == payment_id))
    if preorder_id is None:
        raise HTTPException(404, "Платёж не найден")
    preorder = db.get(Preorder, preorder_id, with_for_update=True, populate_existing=True)
    payment = db.get(Payment, payment_id, with_for_update=True, populate_existing=True)
    return preorder, payment


@router.post("/{payment_id}/confirm", response_model=PaymentResponse)
def confirm_payment(payment_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    require_mock_payment()
    preorder, payment = locked_payment(payment_id, db)
    check_owner(user, preorder.user_id)
    if payment.status == "paid" and preorder.status == "confirmed":
        if not preorder.ticket_code:
            preorder.ticket_code = "POPUTI-" + secrets.token_hex(16).upper()
            db.commit()
        return payment
    now = moscow_now()
    if payment.status != "pending" or preorder.status != "pending" or now >= preorder.departure_time:
        raise HTTPException(409, "Этот платёж нельзя подтвердить")
    if payment.amount != preorder.total_price:
        raise HTTPException(409, "Сумма платежа изменилась")
    payment.status = "paid"
    preorder.status = "confirmed"
    preorder.paid_at = now
    preorder.ticket_code = preorder.ticket_code or "POPUTI-" + secrets.token_hex(16).upper()
    db.commit()
    db.refresh(payment)
    return payment


@router.post("/{payment_id}/fail", response_model=PaymentResponse)
def fail_payment(payment_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    require_mock_payment()
    preorder, payment = locked_payment(payment_id, db)
    check_owner(user, preorder.user_id)
    if payment.status == "failed":
        return payment
    if payment.status != "pending":
        raise HTTPException(409, "Этот платёж нельзя отклонить")
    payment.status = "failed"
    db.commit()
    db.refresh(payment)
    return payment
