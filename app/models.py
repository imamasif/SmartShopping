"""Pydantic request and response schemas for SmartShopping Admin & Customer Storefront APIs."""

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
    image_url: str = ""
    gallery_images: list[str] = Field(default_factory=list)
    video_url: str = ""
    highlights: list[str] = Field(default_factory=list)
    quotes: list[QuoteCreateRequest] = Field(default_factory=list)


class ProductMediaUpdateRequest(BaseModel):
    image_url: str = ""
    gallery_images: list[str] = Field(default_factory=list)
    video_url: str = ""
    highlights: list[str] | None = None
    description: str | None = None


class MediaExtractRequest(BaseModel):
    source_url: str = Field(..., min_length=8, max_length=1000)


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
    show_on_website: bool = True
    featured_section: str = "Featured Deals"
    notes: str = ""


class ListingUpdateRequest(BaseModel):
    amazon_price: float | None = Field(default=None, gt=0)
    status: Literal["ACTIVE", "PAUSED", "DELISTED"] | None = None
    max_supplier_cost: float | None = Field(default=None, gt=0)
    min_margin_pct: float | None = Field(default=None, ge=0, le=80)
    auto_fulfill: bool | None = None
    show_on_website: bool | None = None
    featured_section: str | None = None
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
    return_buffer_days: int | None = Field(default=None, ge=2, le=30)
    max_customer_return_days: int | None = Field(default=None, ge=7, le=90)
    min_customer_return_days: int | None = Field(default=None, ge=3, le=30)
    storefront_free_shipping_threshold: float | None = Field(default=None, ge=0, le=500)
    storefront_flat_shipping: float | None = Field(default=None, ge=0, le=50)
    extra: dict[str, Any] = Field(default_factory=dict)


# ==================== CUSTOMER STOREFRONT SCHEMAS ====================

class CartUpdateRequest(BaseModel):
    session_id: str = Field(..., min_length=3, max_length=80)
    listing_id: int
    quantity: int = Field(..., ge=0, le=50)


class StorefrontCheckoutRequest(BaseModel):
    session_id: str = Field(..., min_length=3, max_length=80)
    customer_name: str = Field(..., min_length=2, max_length=120)
    customer_email: str = Field(..., min_length=5, max_length=160)
    customer_phone: str = Field("", max_length=40)
    shipping_street: str = Field(..., min_length=3, max_length=200)
    shipping_city: str = Field(..., min_length=2, max_length=80)
    shipping_province: str = Field("ON", min_length=2, max_length=40)
    shipping_postal_code: str = Field(..., min_length=3, max_length=20)
    card_brand: str = Field("Visa", max_length=30)
    card_last4: str = Field("4242", min_length=4, max_length=4)
    promo_code: str = Field("", max_length=32)


class WishlistToggleRequest(BaseModel):
    session_id: str = Field(..., min_length=3, max_length=80)
    listing_id: int


class PriceAlertCreateRequest(BaseModel):
    session_id: str = Field(..., min_length=3, max_length=80)
    listing_id: int
    customer_email: str = Field(..., min_length=5, max_length=160)
    target_price: float = Field(..., gt=0)


class ReturnRequestCreate(BaseModel):
    order_id: int
    customer_email: str = Field(..., min_length=5, max_length=160)
    reason: str = Field(..., min_length=3, max_length=200)
    notes: str = Field("", max_length=500)


class ReturnActionRequest(BaseModel):
    action: Literal[
        "approve_label",
        "mark_received_from_customer",
        "mark_returned_to_source",
        "issue_refund_close",
        "reject",
    ]
    note: str = ""
