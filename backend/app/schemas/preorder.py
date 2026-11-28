
from datetime import datetime
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class PreorderCreate(BaseModel):
    user_id: Optional[int] = Field(default=None, gt=0)
    trip_id: int = Field(gt=0)
    seats_count: int = Field(default=1, ge=1, le=10)
    from_stop_id: Optional[int] = Field(default=None, gt=0)
    to_stop_id: Optional[int] = Field(default=None, gt=0)


class PreorderResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    trip_id: Optional[int] = None
    departure_point: str
    destination_point: str
    departure_time: datetime
    seats_count: int
    status: str
    created_at: datetime
    from_stop_id: Optional[int] = None
    to_stop_id: Optional[int] = None
    price_per_seat: Decimal
    total_price: Decimal
    paid_at: Optional[datetime] = None
    cancelled_at: Optional[datetime] = None
    boarded_at: Optional[datetime] = None
    no_show_at: Optional[datetime] = None
    refund_amount: Optional[Decimal] = None
    trip_status: Optional[str] = None
    arrival_time: Optional[datetime] = None
    ticket_code: Optional[str] = None
    cancellation_reason: Optional[str] = None


class CancellationRequest(BaseModel):
    reason: str = Field(default="", max_length=255)
