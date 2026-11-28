from hashlib import sha256

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.models.auth import AuthSession
from app.services.trips import moscow_now

bearer = HTTPBearer(auto_error=False)


def digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    session = db.get(AuthSession, digest(credentials.credentials)) if credentials else None
    if session is None or session.expires_at <= moscow_now():
        raise HTTPException(401, "Войдите в аккаунт", headers={"WWW-Authenticate": "Bearer"})
    user = db.get(User, session.user_id)
    if user is None or not user.is_active:
        raise HTTPException(401, "Аккаунт недоступен")
    return user


def require_staff(user: User = Depends(get_current_user)) -> User:
    if user.role not in ("admin", "dispatcher"):
        raise HTTPException(403, "Нужны права диспетчера")
    return user


def check_owner(user: User, user_id: int) -> None:
    if user.id != user_id and user.role not in ("admin", "dispatcher"):
        raise HTTPException(403, "Этот заказ принадлежит другому пассажиру")


def optional_user(credentials=Depends(bearer), db: Session = Depends(get_db)) -> User | None:
    return get_current_user(credentials, db) if credentials else None
