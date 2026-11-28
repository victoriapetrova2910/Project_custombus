import os
import re
import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.models.auth import AuthChallenge, AuthSession
from app.services.auth import bearer, digest, get_current_user
from app.services.trips import moscow_now

router = APIRouter(prefix="/api/v1/auth", tags=["Аккаунт"])


class PhoneRequest(BaseModel):
    phone: str = Field(max_length=32)


class VerifyRequest(BaseModel):
    challenge_id: str = Field(max_length=64)
    code: str = Field(min_length=4, max_length=8)
    name: str = Field(default="Пассажир", min_length=1, max_length=60)
    consent: bool = False


def profile(user: User):
    return {"id": user.id, "name": user.full_name, "phone": user.phone, "role": user.role}


@router.post("/code")
def request_code(data: PhoneRequest, db: Session = Depends(get_db)):
    phone = re.sub(r"[+ ()-]", "", data.phone)
    if len(phone) == 10:
        phone = "7" + phone
    if len(phone) == 11 and phone[0] == "8":
        phone = "7" + phone[1:]
    if not re.fullmatch(r"7\d{10}", phone):
        raise HTTPException(422, "Укажите номер в формате +7 XXX XXX-XX-XX")
    phone = "+" + phone
    if os.getenv("AUTH_MODE", "demo") != "demo":
        raise HTTPException(503, "Отправка SMS ещё не подключена")
    if not phone.startswith("+7000"):
        raise HTTPException(422, "В прототипе используйте вымышленный номер +7 000 XXX-XX-XX")
    now = moscow_now()
    recent = db.scalar(select(AuthChallenge).where(
        AuthChallenge.phone == phone, AuthChallenge.created_at > now - timedelta(seconds=30),
    ))
    if recent:
        raise HTTPException(429, "Повторный код можно получить через 30 секунд")
    db.execute(delete(AuthChallenge).where(AuthChallenge.phone == phone))
    code = "1234"
    challenge = AuthChallenge(
        id=secrets.token_urlsafe(24), phone=phone, code_hash=digest(code),
        expires_at=now + timedelta(minutes=5), created_at=now, attempts=0,
    )
    db.add(challenge)
    db.commit()
    return {"challenge_id": challenge.id, "demo_code": code, "expires_in": 300, "mode": "demo"}


@router.post("/verify")
def verify(data: VerifyRequest, db: Session = Depends(get_db)):
    challenge = db.get(AuthChallenge, data.challenge_id, with_for_update=True)
    if challenge is None or challenge.expires_at <= moscow_now() or challenge.attempts >= 5:
        raise HTTPException(401, "Запросите новый код")
    if not secrets.compare_digest(challenge.code_hash, digest(data.code)):
        challenge.attempts += 1
        db.commit()
        raise HTTPException(401, "Неверный код")
    user = db.scalar(select(User).where(User.phone == challenge.phone))
    if user is None:
        if not data.consent:
            raise HTTPException(422, "Подтвердите согласие на обработку данных для создания аккаунта")
        demo_id = {"+70000000001": 1, "+70000000002": 900000001}.get(challenge.phone)
        # Старые демонстрационные заказы сохраняют прежнего владельца.
        user = db.get(User, demo_id) if demo_id else None
        if user is None:
            user = User(id=demo_id or (1_000_000_000 + secrets.randbelow(900_000_000)), full_name=data.name.strip() or "Пассажир", phone=challenge.phone,
                        role="dispatcher" if challenge.phone == "+70000000002" else "passenger")
            db.add(user)
            db.flush()
        elif user.phone is None:
            user.phone = challenge.phone
            if challenge.phone == "+70000000002":
                user.role = "dispatcher"
        elif user.phone != challenge.phone:
            raise HTTPException(409, "Этот демонстрационный аккаунт уже используется")
    if data.consent:
        user.consent_at = moscow_now()
        user.consent_version = "2026-11-28"
    if not user.is_active:
        raise HTTPException(403, "Аккаунт недоступен")
    token = secrets.token_urlsafe(40)
    db.add(AuthSession(token_hash=digest(token), user_id=user.id,
                       expires_at=moscow_now() + timedelta(days=7)))
    db.delete(challenge)
    db.commit()
    return {"token": token, "profile": profile(user)}


@router.get("/me")
def me(user: User = Depends(get_current_user)):
    return profile(user)


@router.post("/logout")
def logout(credentials=Depends(bearer), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    db.execute(delete(AuthSession).where(AuthSession.token_hash == digest(credentials.credentials)))
    db.commit()
    return {"ok": True}
