
from decimal import Decimal
from pydantic import BaseModel, ConfigDict, Field


class PaymentCreate(BaseModel):
    preorder_id: int = Field(gt=0)
    amount: Decimal | None = Field(default=None, gt=0, max_digits=10, decimal_places=2)


class PaymentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    preorder_id: int
    amount: float
    status: str
