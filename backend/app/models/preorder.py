from decimal import Decimal
from typing import Optional

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Preorder(Base):
    __tablename__ = "preorders"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        index=True,
    )

    user_id: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )

    trip_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("trips.id"),
        nullable=True,
    )

    from_stop_id: Mapped[Optional[int]] = mapped_column(BigInteger, ForeignKey("stops.id"))
    to_stop_id: Mapped[Optional[int]] = mapped_column(BigInteger, ForeignKey("stops.id"))
    price_per_seat: Mapped[Decimal] = mapped_column(Numeric(10, 2), server_default="83")
    paid_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    cancelled_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    boarded_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    no_show_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    refund_amount: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 2))

    arrival_time: Mapped[Optional[datetime]] = mapped_column(DateTime)
    booking_key: Mapped[Optional[str]] = mapped_column(String(36), unique=True)
    ticket_code: Mapped[Optional[str]] = mapped_column(String(64), unique=True, index=True)
    cancellation_reason: Mapped[Optional[str]] = mapped_column(String(255))

    trip: Mapped[Optional["Trip"]] = relationship(lazy="selectin")

    @property
    def trip_status(self) -> Optional[str]:
        return self.trip.status if self.trip else None

    @property
    def total_price(self) -> Decimal:
        return self.price_per_seat * self.seats_count

    departure_point: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    destination_point: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    departure_time: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
    )

    seats_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
    )

    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="pending",
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.now(),
    )
