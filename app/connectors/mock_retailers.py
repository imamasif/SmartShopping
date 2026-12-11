"""Mock Canadian multi-retailer connector simulating Home Depot, Canadian Tire, Shoppers, Superstore, Walmart, Costco & Staples."""

from __future__ import annotations

import random
import uuid
from typing import Any

from app.config import RETAILERS
from app.connectors.base import RetailerConnector, SupplierOrderResult
from app.pricing import round2


TRACKING_PROGRESSION = {
    "CUSTOMER_CONFIRMED": ("IN_TRANSIT", "Carrier picked up shipment at supplier fulfillment hub."),
    "IN_TRANSIT": ("OUT_FOR_DELIVERY", "Package arrived at local depot and is out for delivery."),
    "OUT_FOR_DELIVERY": ("DELIVERED", "Package delivered to customer doorstep. Proof of delivery logged."),
}


class MockRetailerConnector(RetailerConnector):
    """Deterministic-safe sandbox adapter for all configured Canadian retailers."""

    def __init__(self, rng: random.Random | None = None) -> None:
        self._rng = rng or random.Random()

    def refresh_quote(self, product: dict[str, Any], quote: dict[str, Any]) -> dict[str, Any]:
        """Simulate realistic morning competitor price fluctuations (-6% to +5%) and stock changes."""
        base_price = float(quote["unit_price"])
        pct_move = self._rng.uniform(-0.055, 0.045)
        new_price = round2(max(2.99, base_price * (1.0 + pct_move)))

        # Snap occasionally to .99 or .97 retail endings
        if self._rng.random() < 0.65:
            ending = self._rng.choice([0.99, 0.97, 0.49])
            new_price = round2(max(1.99, int(new_price) + ending))

        meta = RETAILERS.get(quote["retailer_id"], {})
        threshold = float(meta.get("free_shipping_threshold", 50.0))
        default_ship = float(meta.get("default_shipping", 6.99))
        shipping_fee = 0.0 if new_price >= threshold else default_ship

        # 94% chance in-stock on refresh
        in_stock = self._rng.random() > 0.06
        delivery_days = int(meta.get("avg_delivery_days", quote.get("delivery_days", 3)))

        return {
            "unit_price": new_price,
            "shipping_fee": round2(shipping_fee),
            "in_stock": in_stock,
            "delivery_days": delivery_days,
        }

    def verify_live_offer(self, product: dict[str, Any], quote: dict[str, Any]) -> dict[str, Any]:
        """Re-check quote at order time (keeps quote stable in mock unless explicitly out of stock)."""
        return {
            "unit_price": round2(float(quote["unit_price"])),
            "shipping_fee": round2(float(quote["shipping_fee"])),
            "in_stock": bool(quote["in_stock"]),
            "delivery_days": int(quote.get("delivery_days", 3)),
        }

    def place_supplier_order(
        self,
        *,
        product: dict[str, Any],
        quote: dict[str, Any],
        quantity: int,
        shipping_address: dict[str, str],
        simulate_failure: bool = False,
    ) -> SupplierOrderResult:
        retailer_id = quote["retailer_id"]
        meta = RETAILERS.get(retailer_id, {})
        retailer_name = meta.get("name", retailer_id)

        if simulate_failure:
            return SupplierOrderResult(
                success=False,
                retailer_id=retailer_id,
                retailer_name=retailer_name,
                error_message=f"{retailer_name} reported sudden out-of-stock during checkout.",
            )

        if not quote.get("in_stock", True):
            return SupplierOrderResult(
                success=False,
                retailer_id=retailer_id,
                retailer_name=retailer_name,
                error_message=f"{retailer_name} currently out of stock for SKU {product['sku']}.",
            )

        unit_cost = round2(float(quote["unit_price"]))
        shipping_fee = round2(float(quote["shipping_fee"]))
        total_cost = round2((unit_cost + shipping_fee) * quantity)

        prefix = "".join(ch for ch in retailer_id.upper() if ch.isalpha())[:3] or "SUP"
        po_id = f"{prefix}-PO-{uuid.uuid4().hex[:6].upper()}"
        carrier = meta.get("carrier", "Canada Post")
        carrier_prefix = "".join(ch for ch in carrier.upper() if ch.isalpha())[:3] or "TRK"
        tracking = f"{carrier_prefix}{self._rng.randint(100000000, 999999999)}CA"

        return SupplierOrderResult(
            success=True,
            retailer_id=retailer_id,
            retailer_name=retailer_name,
            supplier_po_id=po_id,
            unit_cost=round2(unit_cost + shipping_fee),
            shipping_fee=shipping_fee,
            total_cost=total_cost,
            carrier=carrier,
            tracking_number=tracking,
            estimated_delivery_days=int(quote.get("delivery_days", 3)),
        )

    def advance_carrier_tracking(self, current_status: str, carrier: str, city: str, province: str) -> tuple[str, str]:
        if current_status not in TRACKING_PROGRESSION:
            return current_status, f"Order already in terminal or non-transit state ({current_status})."
        next_status, detail = TRACKING_PROGRESSION[current_status]
        return next_status, f"[{carrier}] {detail} ({city}, {province})"
