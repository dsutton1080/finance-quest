from __future__ import annotations

from pydantic import BaseModel, Field


class LinkTokenRequest(BaseModel):
    item_id: str | None = None


class LinkExchangeRequest(BaseModel):
    public_token: str
    person_id: int = 1  # whose institution this is


class CategoryPatch(BaseModel):
    category: str | None  # None clears the per-transaction override
    apply_to_merchant: bool = False


class ReviewedPatch(BaseModel):
    reviewed: bool


class RecurringCancelPatch(BaseModel):
    cancel_date: str | None = None


class BudgetPut(BaseModel):
    monthly_limit: float


class PersonPut(BaseModel):
    name: str = Field(min_length=1, max_length=24)
    color: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")


class OwnerPatch(BaseModel):
    person_id: int


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    conversation_id: int | None = None
    asker_id: int | None = None          # who is typing (the phone's profile)
    books: str = Field(default="personal", pattern="^(personal|business)$")
    view_person_id: int | None = None    # tab being viewed; None = Together


class BusinessPatch(BaseModel):
    is_business: bool | None  # None restores merchant/account inheritance
    apply_to_merchant: bool = False


class BusinessLabelPut(BaseModel):
    business_label: str = Field(min_length=1, max_length=24)

class FlowPatch(BaseModel):
    flow: str | None
    apply_to_merchant: bool = False

class FlowRulePut(BaseModel):
    flow: str

class ReviewedBatch(BaseModel):
    transaction_ids: list[str] = Field(max_length=200)
    reviewed: bool


class CleanupAnswer(BaseModel):
    flow: str | None = None
    category: str | None = None
