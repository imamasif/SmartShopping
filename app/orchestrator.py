"""End-to-end automated order fulfillment pipeline, supplier failover, tracking, and morning price scanner."""

from __future__ import annotations

import json
import random
import uuid
from typing import Any

from app.config import RETAILERS
from app.connectors.base import AmazonStoreConnector, RetailerConnector
from app.database import Database, utc_now_iso
from app.pricing import analyze_product_pricing, compute_landed_cost, evaluate_margin, round2


SAMPLE_CUSTOMERS = [
    ("Elena Patel", "elena.patel@example.ca", "185 King St W", "Toronto", "ON", "M5H 1J9", "Visa •••• 4242"),
    ("Noah Gagnon", "noah.gagnon@example.ca", "742 Rue Peel", "Montreal", "QC", "H3B 2T6", "Mastercard •••• 6712"),
    ("Sophia Kim", "sophia.kim@example.ca", "1055 W Georgia St", "Vancouver", "BC", "V6E 3P3", "Visa •••• 8914"),
    ("Omar Al-Mansoor", "omar.almansoor@example.ca", "330 5 Ave SW", "Calgary", "AB", "T2P 0L4", "Amex •••• 1008"),
    ("Chloe Bouchard", "chloe.bouchard@example.ca", "220 Sparks St", "Ottawa", "ON", "K1P 5C1", "Visa •••• 3190"),
    ("Ethan MacLeod", "ethan.macleod@example.ca", "1550 Grafton St", "Halifax", "NS", "B3J 2B9", "Mastercard •••• 4421"),
]


class FulfillmentOrchestrator:
    """Coordinates pricing scans, Amazon order intake, cheapest-supplier PO routing, failover, and tracking."""

    def __init__(
        self,
        db: Database,
        retailer_connector: RetailerConnector,
        amazon_connector: AmazonStoreConnector,
    ) -> None:
        self.db = db
        self.retailer = retailer_connector
        self.amazon = amazon_connector

    def _add_event(
        self,
        conn: Any,
        order_id: int,
        stage: str,
        actor: str,
        message: str,
        status: str = "OK",
        metadata: dict[str, Any] | None = None,
    ) -> None:
        conn.execute(
            """
            INSERT INTO order_events (order_id, stage, actor, status, message, metadata_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (order_id, stage, actor, status, message, json.dumps(metadata or {}), utc_now_iso()),
        )

    def run_morning_price_scan(self) -> dict[str, Any]:
        """Refresh competitor prices across all products and record price history snapshots."""
        now = utc_now_iso()
        products_scanned = 0
        quotes_updated = 0
        price_drops = 0

        with self.db.connect() as conn:
            products = [dict(r) for r in conn.execute("SELECT * FROM products ORDER BY id").fetchall()]
            for prod in products:
                products_scanned += 1
                quotes = [
                    dict(r)
                    for r in conn.execute(
                        "SELECT * FROM retailer_quotes WHERE product_id = ?", (prod["id"],)
                    ).fetchall()
                ]
                for q in quotes:
                    old_landed = compute_landed_cost(q["unit_price"], q["shipping_fee"])
                    updated = self.retailer.refresh_quote(prod, q)
                    new_landed = compute_landed_cost(updated["unit_price"], updated["shipping_fee"])
                    if new_landed < old_landed - 0.01:
                        price_drops += 1
                    conn.execute(
                        """
                        UPDATE retailer_quotes
                        SET unit_price = ?, shipping_fee = ?, in_stock = ?, delivery_days = ?, last_checked_at = ?
                        WHERE id = ?
                        """,
                        (
                            updated["unit_price"],
                            updated["shipping_fee"],
                            1 if updated["in_stock"] else 0,
                            updated["delivery_days"],
                            now,
                            q["id"],
                        ),
                    )
                    conn.execute(
                        """
                        INSERT INTO price_history (product_id, retailer_id, landed_cost, recorded_at)
                        VALUES (?, ?, ?, ?)
                        """,
                        (prod["id"], q["retailer_id"], new_landed, now),
                    )
                    quotes_updated += 1

            summary = (
                f"Scanned {products_scanned} products ({quotes_updated} retailer offers); "
                f"found {price_drops} price drop(s)."
            )
            conn.execute(
                """
                INSERT INTO scan_runs (products_scanned, quotes_updated, price_drops_found, summary, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (products_scanned, quotes_updated, price_drops, summary, now),
            )

        return {
            "products_scanned": products_scanned,
            "quotes_updated": quotes_updated,
            "price_drops_found": price_drops,
            "summary": summary,
            "scanned_at": now,
        }

    def process_customer_order(
        self,
        *,
        listing_id: int,
        quantity: int,
        customer_name: str,
        customer_email: str,
        shipping_street: str,
        shipping_city: str,
        shipping_province: str,
        shipping_postal_code: str,
        payment_method_label: str,
        simulate_primary_supplier_failure: bool = False,
    ) -> dict[str, Any]:
        """Full end-to-end fulfillment pipeline: Authorize -> Recheck -> Supplier PO (+ Failover) -> Capture & Notify."""
        settings = self.db.get_settings()
        now = utc_now_iso()

        with self.db.connect() as conn:
            listing_row = conn.execute(
                "SELECT * FROM amazon_listings WHERE id = ?", (listing_id,)
            ).fetchone()
            if not listing_row:
                raise ValueError(f"Amazon listing #{listing_id} not found.")
            listing = dict(listing_row)
            if listing["status"] != "ACTIVE":
                raise ValueError(f"Listing #{listing_id} is {listing['status']}. Only ACTIVE listings can accept orders.")

            product = dict(
                conn.execute("SELECT * FROM products WHERE id = ?", (listing["product_id"],)).fetchone()
            )
            quotes = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM retailer_quotes WHERE product_id = ?", (product["id"],)
                ).fetchall()
            ]

            amazon_unit_price = round2(float(listing["amazon_price"]))
            customer_total = round2(amazon_unit_price * quantity)

            # 1. Authorize customer payment (hold only — captured ONLY after supplier PO succeeds)
            auth = self.amazon.authorize_customer_payment(customer_total, payment_method_label)
            count_row = conn.execute("SELECT COUNT(*) AS c FROM orders").fetchone()
            seq = 1001 + int(count_row["c"])
            order_number = f"SS-ORD-{seq}"
            amazon_order_id = f"702-{random.randint(1000000, 9999999)}-{random.randint(1000000, 9999999)}"

            cur = conn.execute(
                """
                INSERT INTO orders (
                    order_number, amazon_order_id, listing_id, product_id, product_name, sku, category,
                    quantity, customer_name, customer_email, shipping_street, shipping_city,
                    shipping_province, shipping_postal_code, payment_method_label, payment_auth_id,
                    payment_status, amazon_unit_price, customer_total_paid, status, customer_notified,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ORDER_RECEIVED', 0, ?, ?)
                """,
                (
                    order_number,
                    amazon_order_id,
                    listing["id"],
                    product["id"],
                    product["name"],
                    product["sku"],
                    product["category"],
                    quantity,
                    customer_name,
                    customer_email,
                    shipping_street,
                    shipping_city,
                    shipping_province,
                    shipping_postal_code,
                    payment_method_label,
                    auth.auth_id,
                    auth.status,
                    amazon_unit_price,
                    customer_total,
                    now,
                    now,
                ),
            )
            order_id = int(cur.lastrowid)

            self._add_event(
                conn,
                order_id,
                "ORDER_RECEIVED",
                "AmazonStoreConnector",
                f"Order {amazon_order_id} received from {customer_name} for {quantity}x {product['sku']}. {auth.message}",
                metadata={"amazon_order_id": amazon_order_id, "auth_id": auth.auth_id, "amount": customer_total},
            )

            # Check if auto-fulfill is enabled globally and on this listing
            auto_enabled = bool(settings.get("auto_fulfill_enabled", True)) and bool(listing["auto_fulfill"])
            if not auto_enabled:
                reason = "Auto-fulfill is paused. Awaiting manual approval before placing supplier order."
                conn.execute(
                    "UPDATE orders SET status = 'NEEDS_REVIEW', failure_reason = ?, updated_at = ? WHERE id = ?",
                    (reason, utc_now_iso(), order_id),
                )
                self._add_event(conn, order_id, "NEEDS_REVIEW", "FulfillmentOrchestrator", reason, status="WARN")
            else:
                self._attempt_supplier_fulfillment(
                    conn=conn,
                    order_id=order_id,
                    product=product,
                    listing=listing,
                    quotes=quotes,
                    settings=settings,
                    simulate_primary_supplier_failure=simulate_primary_supplier_failure,
                )

        return self.get_order_detail(order_id)

    def _attempt_supplier_fulfillment(
        self,
        *,
        conn: Any,
        order_id: int,
        product: dict[str, Any],
        listing: dict[str, Any],
        quotes: list[dict[str, Any]],
        settings: dict[str, Any],
        simulate_primary_supplier_failure: bool = False,
    ) -> None:
        order = dict(conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone())
        quantity = int(order["quantity"])
        amazon_unit_price = float(order["amazon_unit_price"])
        max_supplier_cost = float(listing["max_supplier_cost"])
        min_margin_pct = float(listing["min_margin_pct"])
        auto_failover = bool(settings.get("auto_failover_enabled", True))

        # 2. Re-verify live offers across all retailers and rank cheapest in-stock first
        verified_candidates: list[dict[str, Any]] = []
        for q in quotes:
            live = self.retailer.verify_live_offer(product, q)
            landed = compute_landed_cost(live["unit_price"], live["shipping_fee"])
            meta = RETAILERS.get(q["retailer_id"], {})
            verified_candidates.append(
                {
                    **q,
                    **live,
                    "landed_cost": landed,
                    "retailer_name": meta.get("name", q["retailer_id"]),
                }
            )

        in_stock_sorted = sorted(
            [c for c in verified_candidates if c["in_stock"]],
            key=lambda x: x["landed_cost"],
        )

        if not in_stock_sorted:
            reason = "All tracked retailers are currently out of stock. Customer payment hold preserved (not charged)."
            conn.execute(
                "UPDATE orders SET status = 'NEEDS_REVIEW', failure_reason = ?, updated_at = ? WHERE id = ?",
                (reason, utc_now_iso(), order_id),
            )
            self._add_event(conn, order_id, "SUPPLIER_RECHECK", "PriceIntelligenceAgent", reason, status="ERROR")
            return

        best = in_stock_sorted[0]
        self._add_event(
            conn,
            order_id,
            "SUPPLIER_RECHECK",
            "PriceIntelligenceAgent",
            f"Checked {len(verified_candidates)} retailers ({len(in_stock_sorted)} in stock). "
            f"Cheapest offer: {best['retailer_name']} at ${best['landed_cost']:.2f}/unit.",
            metadata={"candidates": [{"retailer": c["retailer_name"], "landed_cost": c["landed_cost"]} for c in in_stock_sorted]},
        )

        # 3. Try cheapest qualifying supplier (with automatic failover to 2nd cheapest if enabled)
        shipping_address = {
            "name": order["customer_name"],
            "street": order["shipping_street"],
            "city": order["shipping_city"],
            "province": order["shipping_province"],
            "postal_code": order["shipping_postal_code"],
        }

        chosen_result = None
        chosen_financials = None
        last_reason = "No supplier met your max-cost / minimum-margin guardrails."

        for idx, candidate in enumerate(in_stock_sorted):
            if idx > 0 and not auto_failover:
                break

            fin = evaluate_margin(
                listing_price=amazon_unit_price,
                supplier_landed_cost=candidate["landed_cost"],
                category=product["category"],
                settings=settings,
                quantity=quantity,
            )

            if candidate["landed_cost"] > max_supplier_cost or fin["net_margin_pct"] < min_margin_pct:
                last_reason = (
                    f"Skipped {candidate['retailer_name']} (${candidate['landed_cost']:.2f} landed, "
                    f"{fin['net_margin_pct']:.1f}% net margin) — violates guardrails "
                    f"(max cost ${max_supplier_cost:.2f}, min margin {min_margin_pct:.1f}%)."
                )
                self._add_event(conn, order_id, "GUARDRAIL_CHECK", "RiskGuardAgent", last_reason, status="WARN")
                continue

            should_fail = bool(simulate_primary_supplier_failure and idx == 0)
            po_result = self.retailer.place_supplier_order(
                product=product,
                quote=candidate,
                quantity=quantity,
                shipping_address=shipping_address,
                simulate_failure=should_fail,
            )

            if po_result.success:
                chosen_result = po_result
                chosen_financials = fin
                self._add_event(
                    conn,
                    order_id,
                    "SUPPLIER_ORDER_PLACED",
                    "FulfillmentAgent",
                    f"Placed PO {po_result.supplier_po_id} at {po_result.retailer_name} for "
                    f"${po_result.total_cost:.2f} (carrier: {po_result.carrier}, tracking: {po_result.tracking_number}).",
                    metadata={
                        "retailer_id": po_result.retailer_id,
                        "supplier_po_id": po_result.supplier_po_id,
                        "total_cost": po_result.total_cost,
                        "carrier": po_result.carrier,
                        "tracking_number": po_result.tracking_number,
                    },
                )
                break
            else:
                last_reason = po_result.error_message
                fail_msg = f"Primary supplier attempt failed at {po_result.retailer_name}: {po_result.error_message}"
                if auto_failover and idx + 1 < len(in_stock_sorted):
                    fail_msg += " Auto-failing over to next cheapest qualifying retailer..."
                self._add_event(conn, order_id, "SUPPLIER_FAILOVER", "FulfillmentAgent", fail_msg, status="WARN")

        if not chosen_result or not chosen_financials:
            conn.execute(
                "UPDATE orders SET status = 'NEEDS_REVIEW', failure_reason = ?, updated_at = ? WHERE id = ?",
                (last_reason, utc_now_iso(), order_id),
            )
            self._add_event(
                conn,
                order_id,
                "NEEDS_REVIEW",
                "FulfillmentOrchestrator",
                f"Order held for review without charging customer. {last_reason}",
                status="ERROR",
            )
            return

        # 4. Supplier order succeeded -> Capture customer payment at YOUR Amazon price & confirm to customer
        capture = self.amazon.capture_customer_payment(order["payment_auth_id"], chosen_financials["gross_revenue"])
        notify = self.amazon.notify_customer(
            customer_email=order["customer_email"],
            amazon_order_id=order["amazon_order_id"],
            subject=f"Order Confirmed — {order['amazon_order_id']}",
            body=(
                f"Hi {order['customer_name']}, your order for {quantity}x {product['name']} is confirmed! "
                f"Carrier: {chosen_result.carrier}, Tracking: {chosen_result.tracking_number}."
            ),
        )

        overhead_total = round2(chosen_financials["return_buffer"] + chosen_financials["payment_overhead"])
        conn.execute(
            """
            UPDATE orders
            SET payment_status = ?,
                supplier_retailer_id = ?,
                supplier_retailer_name = ?,
                supplier_po_id = ?,
                supplier_unit_cost = ?,
                supplier_total_cost = ?,
                amazon_fee = ?,
                overhead_buffer = ?,
                net_profit = ?,
                net_margin_pct = ?,
                carrier = ?,
                tracking_number = ?,
                status = 'CUSTOMER_CONFIRMED',
                customer_notified = 1,
                failure_reason = '',
                updated_at = ?
            WHERE id = ?
            """,
            (
                capture.status,
                chosen_result.retailer_id,
                chosen_result.retailer_name,
                chosen_result.supplier_po_id,
                chosen_result.unit_cost,
                chosen_result.total_cost,
                chosen_financials["amazon_fee"],
                overhead_total,
                chosen_financials["net_profit"],
                chosen_financials["net_margin_pct"],
                chosen_result.carrier,
                chosen_result.tracking_number,
                utc_now_iso(),
                order_id,
            ),
        )

        self._add_event(
            conn,
            order_id,
            "CUSTOMER_CONFIRMED",
            "AmazonStoreConnector",
            f"{capture.message} Your net cut: ${chosen_financials['net_profit']:.2f} "
            f"({chosen_financials['net_margin_pct']:.1f}% margin). Confirmation dispatched to {order['customer_email']}.",
            metadata={"notification": notify, "net_profit": chosen_financials["net_profit"]},
        )

    def simulate_random_order(
        self,
        listing_id: int | None = None,
        simulate_primary_supplier_failure: bool = False,
    ) -> dict[str, Any]:
        with self.db.connect() as conn:
            if listing_id is not None:
                row = conn.execute(
                    "SELECT id FROM amazon_listings WHERE id = ? AND status = 'ACTIVE'", (listing_id,)
                ).fetchone()
                if not row:
                    raise ValueError("Selected listing is not active.")
                target_listing_id = int(row["id"])
            else:
                rows = conn.execute("SELECT id FROM amazon_listings WHERE status = 'ACTIVE'").fetchall()
                if not rows:
                    raise ValueError("No ACTIVE Amazon listings found. Publish a product first!")
                target_listing_id = int(random.choice(rows)["id"])

        name, email, street, city, prov, postal, pay = random.choice(SAMPLE_CUSTOMERS)
        qty = random.choice([1, 1, 1, 2])
        return self.process_customer_order(
            listing_id=target_listing_id,
            quantity=qty,
            customer_name=name,
            customer_email=email,
            shipping_street=street,
            shipping_city=city,
            shipping_province=prov,
            shipping_postal_code=postal,
            payment_method_label=pay,
            simulate_primary_supplier_failure=simulate_primary_supplier_failure,
        )

    def perform_order_action(self, order_id: int, action: str, note: str = "") -> dict[str, Any]:
        settings = self.db.get_settings()
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
            if not row:
                raise ValueError(f"Order #{order_id} not found.")
            order = dict(row)

            if action == "advance_tracking":
                next_status, detail = self.retailer.advance_carrier_tracking(
                    order["status"],
                    order["carrier"] or "Canada Post",
                    order["shipping_city"],
                    order["shipping_province"],
                )
                if next_status == order["status"]:
                    raise ValueError(detail)
                conn.execute(
                    "UPDATE orders SET status = ?, updated_at = ? WHERE id = ?",
                    (next_status, utc_now_iso(), order_id),
                )
                self.amazon.notify_customer(
                    order["customer_email"],
                    order["amazon_order_id"],
                    f"Order Update ({next_status.replace('_', ' ').title()})",
                    detail,
                )
                self._add_event(conn, order_id, next_status, "CarrierTracker", detail)

            elif action == "retry_fulfillment":
                if order["status"] != "NEEDS_REVIEW":
                    raise ValueError("Only orders in NEEDS_REVIEW state can retry fulfillment.")
                listing = dict(
                    conn.execute("SELECT * FROM amazon_listings WHERE id = ?", (order["listing_id"],)).fetchone()
                )
                product = dict(
                    conn.execute("SELECT * FROM products WHERE id = ?", (order["product_id"],)).fetchone()
                )
                quotes = [
                    dict(r)
                    for r in conn.execute(
                        "SELECT * FROM retailer_quotes WHERE product_id = ?", (product["id"],)
                    ).fetchall()
                ]
                self._add_event(
                    conn,
                    order_id,
                    "RETRY_REQUESTED",
                    "Operator",
                    note or "Manual retry triggered by store operator.",
                )
                self._attempt_supplier_fulfillment(
                    conn=conn,
                    order_id=order_id,
                    product=product,
                    listing=listing,
                    quotes=quotes,
                    settings=settings,
                    simulate_primary_supplier_failure=False,
                )

            elif action == "cancel_and_refund":
                if order["status"] in ("DELIVERED", "CANCELLED"):
                    raise ValueError(f"Cannot cancel order in {order['status']} state.")
                reason = note or "Cancelled by store operator."
                void_res = self.amazon.void_customer_payment(order["payment_auth_id"], reason)
                conn.execute(
                    """
                    UPDATE orders
                    SET status = 'CANCELLED', payment_status = ?, failure_reason = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (void_res.status, reason, utc_now_iso(), order_id),
                )
                self.amazon.notify_customer(
                    order["customer_email"],
                    order["amazon_order_id"],
                    f"Order Cancelled — {order['amazon_order_id']}",
                    f"Your order has been cancelled and payment hold released. {reason}",
                )
                self._add_event(conn, order_id, "CANCELLED", "Operator", void_res.message, status="WARN")

        return self.get_order_detail(order_id)

    def get_order_detail(self, order_id: int) -> dict[str, Any]:
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
            if not row:
                raise ValueError(f"Order #{order_id} not found.")
            order = dict(row)
            events = [
                {
                    **dict(ev),
                    "metadata": json.loads(ev["metadata_json"] or "{}"),
                }
                for ev in conn.execute(
                    "SELECT * FROM order_events WHERE order_id = ? ORDER BY id ASC", (order_id,)
                ).fetchall()
            ]
            order["events"] = events
            return order
