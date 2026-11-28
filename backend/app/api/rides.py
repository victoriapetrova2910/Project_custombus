from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.schemas.preorder import PreorderResponse
from app.services.auth import get_current_user
from app.services.ride_planning import book_ride, quote_ride
from app.services.trips import TripServiceError

router = APIRouter(prefix="/api/v1/rides", tags=["Поездки по заявкам"])


class RidePoint(BaseModel):
    stop_id: int | None = Field(default=None, gt=0)
    label: str = Field(min_length=1, max_length=255)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class RideRequest(BaseModel):
    origin: RidePoint
    destination: RidePoint
    mode: Literal["now", "scheduled"] = "scheduled"
    time_mode: Literal["departure", "arrival"] = "departure"
    departure_time: datetime | None = None
    seats_count: int = Field(default=1, ge=1, le=10)

    @model_validator(mode="after")
    def scheduled_time(self):
        if self.mode == "scheduled" and self.departure_time is None:
            raise ValueError("Укажите время предзаказа")
        return self


class RideBooking(RideRequest):
    booking_key: UUID


@router.post("/quote")
def quote(data: RideRequest, db: Session = Depends(get_db)):
    try:
        return quote_ride(db, data)
    except TripServiceError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc


@router.post("", response_model=PreorderResponse, status_code=201)
def book(data: RideBooking, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        return book_ride(db, data, user)
    except TripServiceError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc
