"""Pydantic request and response schemas for SmartShopping API."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


class QuoteCreateRequest(BaseModel):
    retailer_id: str = Field(..., min_length=2)
    unit_price: float = Field(..., gt=0)
    shipping_fee: float = Field(0.0, ge=0)
    in_stock: bool = True
    delivery_days: int = Field(3, ge=1, le=21)
    product_url: str = ""


class ProductCreateRequest(BaseModel):
    sku: str = Field(..., min_length=2, max_length=64)
    name: str = Field(..., min_length=2, max_length=200)
    brand: str = Field(..., min_length=1, max_length=100)
    category: str = Field(..., min_length=2, max_length=80)
    upc: str = ""
    description: str = ""
    morning_pick: bool = True
    quotes: list[QuoteCreateRequest] = Field(default_factory=list)


class PriceEvaluateRequest(BaseModel):
    product_id: int
    listing_price: float = Field(..., gt=0)


class MorningPickToggleRequest(BaseModel):
    morning_pick: bool


class ListingPublishRequest(BaseModel):
    product_id: int
    amazon_price: float = Field(..., gt=0)
    max_supplier_cost: float | None = Field(default=None, gt=0)
    min_margin_pct: float | None = Field(default=None, ge=0, le=80)
    auto_fulfill: bool = True
    notes: str = ""


class ListingUpdateRequest(BaseModel):
    amazon_price: float | None = Field(default=None, gt=0)
    status: Literal["ACTIVE", "PAUSED", "DELISTED"] | None = None
    max_supplier_cost: float | None = Field(default=None, gt=0)
    min_margin_pct: float | None = Field(default=None, ge=0, le=80)
    auto_fulfill: bool | None = None
    notes: str | None = None


class CustomerOrderCreateRequest(BaseModel):
    listing_id: int
    quantity: int = Field(1, ge=1, le=20)
    customer_name: str = Field(..., min_length=2, max_length=120)
    customer_email: str = Field(..., min_length=5, max_length=160)
    shipping_street: str = Field(..., min_length=3, max_length=200)
    shipping_city: str = Field(..., min_length=2, max_length=80)
    shipping_province: str = Field("ON", min_length=2, max_length=40)
    shipping_postal_code: str = Field(..., min_length=3, max_length=20)
    payment_method_label: str = Field("Visa •••• 4242", max_length=80)
    simulate_primary_supplier_failure: bool = False


class RandomOrderSimulateRequest(BaseModel):
    listing_id: int | None = None
    simulate_primary_supplier_failure: bool = False


class OrderActionRequest(BaseModel):
    action: Literal["advance_tracking", "retry_fulfillment", "cancel_and_refund"]
    note: str = ""


class SettingsUpdateRequest(BaseModel):
    amazon_store_name: str | None = None
    amazon_seller_id: str | None = None
    default_min_margin_pct: float | None = Field(default=None, ge=0, le=70)
    target_margin_pct: float | None = Field(default=None, ge=5, le=80)
    return_risk_buffer_pct: float | None = Field(default=None, ge=0, le=25)
    payment_overhead_pct: float | None = Field(default=None, ge=0, le=15)
    auto_fulfill_enabled: bool | None = None
    auto_failover_enabled: bool | None = None
    max_price_drift_pct: float | None = Field(default=None, ge=0, le=50)
    extra: dict[str, Any] = Field(default_factory=dict)
