"""Abstract connector contracts so Mock adapters can be swapped cleanly for Live APIs."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass
class SupplierOrderResult:
    success: bool
    retailer_id: str
    retailer_name: str
    supplier_po_id: str = ""
    unit_cost: float = 0.0
    shipping_fee: float = 0.0
    total_cost: float = 0.0
    carrier: str = ""
    tracking_number: str = ""
    estimated_delivery_days: int = 3
    error_message: str = ""


@dataclass
class PaymentActionResult:
    success: bool
    auth_id: str
    status: str
    message: str


class RetailerConnector(ABC):
    """Interface for competitor price fetching, stock checks, and automated supplier PO placement."""

    @abstractmethod
    def refresh_quote(self, product: dict[str, Any], quote: dict[str, Any]) -> dict[str, Any]:
        """Return updated unit_price, shipping_fee, in_stock, delivery_days."""

    @abstractmethod
    def verify_live_offer(self, product: dict[str, Any], quote: dict[str, Any]) -> dict[str, Any]:
        """Re-verify price and stock right before committing a supplier purchase order."""

    @abstractmethod
    def place_supplier_order(
        self,
        *,
        product: dict[str, Any],
        quote: dict[str, Any],
        quantity: int,
        shipping_address: dict[str, str],
        simulate_failure: bool = False,
    ) -> SupplierOrderResult:
        """Submit purchase order to supplier and return PO ID & carrier tracking."""

    @abstractmethod
    def advance_carrier_tracking(self, current_status: str, carrier: str, city: str, province: str) -> tuple[str, str]:
        """Advance shipment tracking to the next carrier milestone."""


class AmazonStoreConnector(ABC):
    """Interface for Amazon Seller Central SP-API listing, payment capture, and buyer notifications."""

    @abstractmethod
    def publish_listing(self, product: dict[str, Any], amazon_price: float, seller_id: str) -> str:
        """Publish or sync SKU to Amazon store and return ASIN."""

    @abstractmethod
    def authorize_customer_payment(self, amount: float, payment_label: str) -> PaymentActionResult:
        """Verify/hold customer payment authorization when an Amazon order arrives."""

    @abstractmethod
    def capture_customer_payment(self, auth_id: str, amount: float) -> PaymentActionResult:
        """Capture customer payment once supplier order is confirmed."""

    @abstractmethod
    def void_customer_payment(self, auth_id: str, reason: str) -> PaymentActionResult:
        """Release authorization / refund customer if order cannot be fulfilled safely."""

    @abstractmethod
    def notify_customer(self, customer_email: str, amazon_order_id: str, subject: str, body: str) -> dict[str, Any]:
        """Dispatch customer status update (order confirmed, shipped, delivered)."""
