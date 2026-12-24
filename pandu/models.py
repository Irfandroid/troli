from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

Intent = Literal["greeting", "search", "price", "stock", "shipping", "checkout", "handoff", "unknown"]
Status = Literal["answered", "clarify", "handoff"]


class Variant(BaseModel):
    id: str
    size: str
    color: str
    stock: int


class Product(BaseModel):
    id: str
    title: str
    price_idr: int
    description: str
    tags: list[str]
    variants: list[Variant]


class Catalog(BaseModel):
    store_name: str
    shop_domain: str
    currency: str = "IDR"
    products: list[Product]


class ProductCard(BaseModel):
    id: str
    title: str
    price_idr: int
    description: str
    tags: list[str]
    variants: list[Variant]


class ToolError(BaseModel):
    code: str
    message: str


class ToolResult(BaseModel):
    ok: bool
    data: dict[str, Any] | None = None
    error: ToolError | None = None


class HandoffTicket(BaseModel):
    id: str
    session_id: str
    category: str
    reason: str
    message: str
    created_at: str
    status: Literal["open", "closed"] = "open"


class SessionState(BaseModel):
    session_id: str
    last_product_id: str | None = None
    last_variant_id: str | None = None
    last_city: str | None = None
    last_qty: int | None = None
    pending_intent: str | None = None


class ChatRequest(BaseModel):
    session_id: str | None = Field(default=None, max_length=128)
    message: str = Field(max_length=4000)
    city: str | None = Field(default=None, max_length=100)


class ChatMeta(BaseModel):
    tool_calls: list[str] = Field(default_factory=list)
    latency_ms: float


class ChatResponse(BaseModel):
    session_id: str
    reply: str
    status: Status
    intent: Intent
    products: list[ProductCard] = Field(default_factory=list)
    checkout_url: str | None = None
    handoff_id: str | None = None
    trace_id: str
    meta: ChatMeta


class HealthResponse(BaseModel):
    status: str = "ok"
    planner: str = "rules"
    shop_domain: str


class Metrics(BaseModel):
    sessions: int
    questions: int
    product_matches: int
    checkout_links: int
    handoffs: int
    checkout_link_rate: float
    handoff_rate: float
