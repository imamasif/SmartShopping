"""Mock Amazon Seller Central SP-API connector (cleanly swappable for Live SP-API)."""

from __future__ import annotations

import hashlib
import uuid
from typing import Any

from app.connectors.base import AmazonStoreConnector, PaymentActionResult


class MockAmazonStoreConnector(AmazonStoreConnector):
    """Simulates Amazon Seller Central listing management, payment capture, and buyer messaging."""

    def publish_listing(self, product: dict[str, Any], amazon_price: float, seller_id: str) -> str:
        digest = hashlib.sha1(f"{seller_id}:{product['sku']}".encode("utf-8")).hexdigest()[:7].upper()
        return f"B0S{digest}"

    def authorize_customer_payment(self, amount: float, payment_label: str) -> PaymentActionResult:
        auth_id = f"AMZ-AUTH-{uuid.uuid4().hex[:8].upper()}"
        return PaymentActionResult(
            success=True,
            auth_id=auth_id,
            status="AUTHORIZED",
            message=f"Authorized CAD ${amount:.2f} via {payment_label} (hold pending supplier confirmation).",
        )

    def capture_customer_payment(self, auth_id: str, amount: float) -> PaymentActionResult:
        return PaymentActionResult(
            success=True,
            auth_id=auth_id,
            status="CAPTURED",
            message=f"Captured CAD ${amount:.2f} under {auth_id} after supplier purchase order succeeded.",
        )

    def void_customer_payment(self, auth_id: str, reason: str) -> PaymentActionResult:
        return PaymentActionResult(
            success=True,
            auth_id=auth_id,
            status="VOIDED",
            message=f"Released authorization {auth_id}. Reason: {reason}",
        )

    def notify_customer(self, customer_email: str, amazon_order_id: str, subject: str, body: str) -> dict[str, Any]:
        return {
            "sent": True,
            "channel": "mock_amazon_buyer_messaging",
            "to": customer_email,
            "amazon_order_id": amazon_order_id,
            "subject": subject,
            "preview": body[:160],
        }
