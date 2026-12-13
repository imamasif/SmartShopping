"""End-to-end automated order fulfillment, storefront multi-item checkout, price alerts & return-margin RMA engine."""

from __future__ import annotations

import json
import random
import uuid
from typing import Any

from app.config import RETAILERS, get_tax_rate
from app.connectors.base import AmazonStoreConnector, RetailerConnector
from app.database import Database, utc_now_iso
from app.pricing import compute_landed_cost, evaluate_margin, round2
from app.returns import calculate_return_policy


SAMPLE_CUSTOMERS = [
    ("Elena Patel", "elena.patel@example.ca", "185 King St W", "Toronto", "ON", "M5H 1J9", "Visa •••• 4242"),
    ("Noah Gagnon", "noah.gagnon@example.ca", "742 Rue Peel", "Montreal", "QC", "H3B 2T6", "Mastercard •••• 6712"),
    ("Sophia Kim", "sophia.kim@example.ca", "1055 W Georgia St", "Vancouver", "BC", "V6E 3P3", "Visa •••• 8914"),
    ("Omar Al-Mansoor", "omar.almansoor@example.ca", "330 5 Ave SW", "Calgary", "AB", "T2P 0L4", "Amex •••• 1008"),
    ("Chloe Bouchard", "chloe.bouchard@example.ca", "220 Sparks St", "Ottawa", "ON", "K1P 5C1", "Visa •••• 3190"),
    ("Ethan MacLeod", "ethan.macleod@example.ca", "1550 Grafton St", "Halifax", "NS", "B3J 2B9", "Mastercard •••• 4421"),
]

RMA_TRANSITIONS = {
    "approve_label": ("APPROVED_LABEL_SENT", "Approved return & emailed prepaid inbound shipping label to customer."),
    "mark_received_from_customer": ("RECEIVED_FROM_CUSTOMER", "Package received back at our hub & inspected within safety buffer."),
    "mark_returned_to_source": ("RETURNED_TO_SOURCE", "Item shipped back to original source retailer before source return deadline."),
    "issue_refund_close": ("REFUNDED_CLOSED", "Customer refund issued & source retailer credit reconciled. RMA closed."),
    "reject": ("REJECTED", "Return request rejected by store administrator."),
}


class FulfillmentOrchestrator:
    """Coordinates pricing scans, order intake, cheapest-supplier PO routing, failover, price alerts & RMAs."""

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

    def evaluate_price_alerts(self) -> list[dict[str, Any]]:
        """Check all ACTIVE customer price alerts against live storefront listing prices and trigger matches."""
        now = utc_now_iso()
        triggered: list[dict[str, Any]] = []
        with self.db.connect() as conn:
            rows = conn.execute(
                """
                SELECT a.*, l.amazon_price, l.status AS listing_status, l.show_on_website, p.name AS product_name
                FROM price_alerts a
                JOIN amazon_listings l ON l.id = a.listing_id
                JOIN products p ON p.id = a.product_id
                WHERE a.status = 'ACTIVE'
                """
            ).fetchall()
            for r in rows:
                if r["listing_status"] == "ACTIVE" and int(r["show_on_website"]) == 1:
                    current_price = float(r["amazon_price"])
                    if current_price <= float(r["target_price"]):
                        conn.execute(
                            """
                            UPDATE price_alerts
                            SET status = 'TRIGGERED', triggered_price = ?, notified_at = ?
                            WHERE id = ?
                            """,
                            (current_price, now, r["id"]),
                        )
                        self.amazon.notify_customer(
                            r["customer_email"],
                            f"ALERT-{r['id']}",
                            f"Price Drop Alert: {r['product_name']} is now ${current_price:.2f}!",
                            f"Good news! {r['product_name']} dropped to ${current_price:.2f} (your target: ${float(r['target_price']):.2f}).",
                        )
                        triggered.append(
                            {
                                "id": r["id"],
                                "product_name": r["product_name"],
                                "customer_email": r["customer_email"],
                                "target_price": float(r["target_price"]),
                                "triggered_price": current_price,
                            }
                        )
        return triggered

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
                        "INSERT INTO price_history (product_id, retailer_id, landed_cost, recorded_at) VALUES (?, ?, ?, ?)",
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

        triggered_alerts = self.evaluate_price_alerts()
        return {
            "products_scanned": products_scanned,
            "quotes_updated": quotes_updated,
            "price_drops_found": price_drops,
            "alerts_triggered": len(triggered_alerts),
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
                raise ValueError(f"Listing #{listing_id} not found.")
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
                    order_number, amazon_order_id, listing["id"], product["id"], product["name"], product["sku"],
                    product["category"], quantity, customer_name, customer_email, shipping_street,
                    shipping_city, shipping_province, shipping_postal_code, payment_method_label,
                    auth.auth_id, auth.status, amazon_unit_price, customer_total, now, now,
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

        verified_candidates: list[dict[str, Any]] = []
        for q in quotes:
            live = self.retailer.verify_live_offer(product, q)
            landed = compute_landed_cost(live["unit_price"], live["shipping_fee"])
            meta = RETAILERS.get(q["retailer_id"], {})
            verified_candidates.append(
                {**q, **live, "landed_cost": landed, "retailer_name": meta.get("name", q["retailer_id"])}
            )

        in_stock_sorted = sorted([c for c in verified_candidates if c["in_stock"]], key=lambda x: x["landed_cost"])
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

        # Compute protected return window with buffer before source retailer deadline
        ret_policy = calculate_return_policy(
            retailer_id=chosen_result.retailer_id,
            category=product["category"],
            settings=settings,
            order_date_iso=order["created_at"],
        )

        capture = self.amazon.capture_customer_payment(order["payment_auth_id"], chosen_financials["gross_revenue"])
        notify = self.amazon.notify_customer(
            customer_email=order["customer_email"],
            amazon_order_id=order["amazon_order_id"],
            subject=f"Order Confirmed — {order['amazon_order_id']}",
            body=(
                f"Hi {order['customer_name']}, your order for {quantity}x {product['name']} is confirmed! "
                f"Carrier: {chosen_result.carrier}, Tracking: {chosen_result.tracking_number}. "
                f"Easy {ret_policy['customer_return_window_days']}-day return guarantee included."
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
                customer_return_window_days = ?,
                source_return_window_days = ?,
                customer_return_deadline = ?,
                source_return_deadline = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                capture.status, chosen_result.retailer_id, chosen_result.retailer_name, chosen_result.supplier_po_id,
                chosen_result.unit_cost, chosen_result.total_cost, chosen_financials["amazon_fee"], overhead_total,
                chosen_financials["net_profit"], chosen_financials["net_margin_pct"], chosen_result.carrier,
                chosen_result.tracking_number,
                ret_policy["customer_return_window_days"], ret_policy["source_return_window_days"],
                ret_policy["customer_return_deadline"], ret_policy["source_return_deadline"],
                utc_now_iso(), order_id,
            ),
        )

        self._add_event(
            conn,
            order_id,
            "CUSTOMER_CONFIRMED",
            "AmazonStoreConnector",
            f"{capture.message} Net cut: ${chosen_financials['net_profit']:.2f} "
            f"({chosen_financials['net_margin_pct']:.1f}%). Return window locked: "
            f"{ret_policy['customer_return_window_days']}d customer vs {ret_policy['source_return_window_days']}d source "
            f"({ret_policy['effective_buffer_days']}d safety buffer).",
            metadata={"notification": notify, "net_profit": chosen_financials["net_profit"], "return_policy": ret_policy},
        )

    def process_storefront_checkout(
        self,
        *,
        session_id: str,
        customer_name: str,
        customer_email: str,
        shipping_street: str,
        shipping_city: str,
        shipping_province: str,
        shipping_postal_code: str,
        card_brand: str,
        card_last4: str,
        promo_code: str = "",
    ) -> dict[str, Any]:
        """Convert customer's multi-item storefront shopping cart into fulfilled orders & clear cart."""
        settings = self.db.get_settings()
        with self.db.connect() as conn:
            cart_rows = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT c.listing_id, c.quantity, l.amazon_price, l.status, l.show_on_website, p.name AS product_name
                    FROM cart_items c
                    JOIN amazon_listings l ON l.id = c.listing_id
                    JOIN products p ON p.id = l.product_id
                    WHERE c.session_id = ?
                    ORDER BY c.id ASC
                    """,
                    (session_id,),
                ).fetchall()
            ]
        if not cart_rows:
            raise ValueError("Your shopping cart is empty.")

        for row in cart_rows:
            if row["status"] != "ACTIVE" or int(row["show_on_website"]) != 1:
                raise ValueError(f"Item '{row['product_name']}' is no longer available on the storefront.")

        payment_label = f"{card_brand} •••• {card_last4}"
        created_orders: list[dict[str, Any]] = []
        subtotal = 0.0

        for row in cart_rows:
            order = self.process_customer_order(
                listing_id=int(row["listing_id"]),
                quantity=int(row["quantity"]),
                customer_name=customer_name,
                customer_email=customer_email,
                shipping_street=shipping_street,
                shipping_city=shipping_city,
                shipping_province=shipping_province,
                shipping_postal_code=shipping_postal_code,
                payment_method_label=payment_label,
            )
            created_orders.append(order)
            subtotal = round2(subtotal + float(order["customer_total_paid"]))

        free_thresh = float(settings.get("storefront_free_shipping_threshold", 50.0))
        flat_ship = float(settings.get("storefront_flat_shipping", 6.99))
        shipping_fee = 0.0 if subtotal >= free_thresh else flat_ship
        promo_discount = round2(subtotal * 0.05) if promo_code.strip().upper() == "SMART5" else 0.0
        taxable = max(0.0, subtotal - promo_discount)
        tax_rate = get_tax_rate(shipping_province)
        tax_amount = round2(taxable * tax_rate)
        grand_total = round2(taxable + shipping_fee + tax_amount)

        with self.db.connect() as conn:
            conn.execute("DELETE FROM cart_items WHERE session_id = ?", (session_id,))

        return {
            "checkout_id": f"CHK-{uuid.uuid4().hex[:8].upper()}",
            "customer_name": customer_name,
            "customer_email": customer_email,
            "payment_method_label": payment_label,
            "subtotal": subtotal,
            "promo_discount": promo_discount,
            "shipping_fee": shipping_fee,
            "tax_rate_pct": round2(tax_rate * 100.0),
            "tax_amount": tax_amount,
            "grand_total": grand_total,
            "orders": created_orders,
        }

    def create_return_request(
        self,
        *,
        order_id: int,
        customer_email: str,
        reason: str,
        notes: str = "",
    ) -> dict[str, Any]:
        """Validate smart return window and generate an RMA with protected source-return buffer."""
        settings = self.db.get_settings()
        now = utc_now_iso()
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
            if not row:
                raise ValueError(f"Order #{order_id} not found.")
            order = dict(row)
            if order["status"] == "CANCELLED":
                raise ValueError("Cancelled orders cannot be returned.")
            if order["customer_email"].strip().lower() != customer_email.strip().lower():
                raise ValueError("Email address does not match the customer on this order.")

            existing = conn.execute(
                "SELECT id, rma_number FROM return_requests WHERE order_id = ? AND status != 'REJECTED'",
                (order_id,),
            ).fetchone()
            if existing:
                raise ValueError(f"Return request {existing['rma_number']} already exists for this order.")

            pol = calculate_return_policy(
                retailer_id=order["supplier_retailer_id"] or "superstore",
                category=order["category"],
                settings=settings,
                order_date_iso=order["created_at"],
            )
            if not pol["eligible_for_return"]:
                raise ValueError(
                    f"Customer return window ({pol['customer_return_window_days']} days) has closed "
                    f"on {pol['customer_return_deadline'][:10]}."
                )

            rma_number = f"RMA-{uuid.uuid4().hex[:6].upper()}"
            label_code = f"PREPAID-CA-{uuid.uuid4().hex[:8].upper()}"
            cur = conn.execute(
                """
                INSERT INTO return_requests (
                    rma_number, order_id, order_number, product_name, sku,
                    customer_name, customer_email, supplier_retailer_id, supplier_retailer_name,
                    supplier_po_id, reason, notes, refund_amount,
                    customer_return_window_days, source_return_window_days, buffer_days,
                    customer_return_deadline, source_return_deadline, return_label_code,
                    status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'REQUESTED', ?, ?)
                """,
                (
                    rma_number, order["id"], order["order_number"], order["product_name"], order["sku"],
                    order["customer_name"], order["customer_email"], order["supplier_retailer_id"],
                    order["supplier_retailer_name"], order["supplier_po_id"], reason.strip(), notes.strip(),
                    order["customer_total_paid"],
                    pol["customer_return_window_days"], pol["source_return_window_days"], pol["effective_buffer_days"],
                    pol["customer_return_deadline"], pol["source_return_deadline"], label_code,
                    now, now,
                ),
            )
            rma_id = int(cur.lastrowid)

            self._add_event(
                conn,
                order["id"],
                "RETURN_REQUESTED",
                "ReturnMarginEngine",
                f"Customer opened {rma_number} ({reason}). Protected source-return buffer: "
                f"{pol['effective_buffer_days']} days (Customer deadline {pol['customer_return_deadline'][:10]} "
                f"vs {pol['retailer_name']} deadline {pol['source_return_deadline'][:10]}).",
                status="WARN",
            )
            return dict(conn.execute("SELECT * FROM return_requests WHERE id = ?", (rma_id,)).fetchone())

    def advance_return_request(self, return_id: int, action: str, note: str = "") -> dict[str, Any]:
        if action not in RMA_TRANSITIONS:
            raise ValueError(f"Unsupported return action: {action}")
        next_status, default_msg = RMA_TRANSITIONS[action]
        now = utc_now_iso()

        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM return_requests WHERE id = ?", (return_id,)).fetchone()
            if not row:
                raise ValueError(f"Return request #{return_id} not found.")
            rma = dict(row)

            conn.execute(
                "UPDATE return_requests SET status = ?, updated_at = ? WHERE id = ?",
                (next_status, now, return_id),
            )
            if next_status == "REFUNDED_CLOSED":
                conn.execute(
                    "UPDATE orders SET payment_status = 'REFUNDED', updated_at = ? WHERE id = ?",
                    (now, rma["order_id"]),
                )

            msg = f"[{rma['rma_number']}] {default_msg}" + (f" Note: {note}" if note else "")
            self._add_event(conn, rma["order_id"], f"RMA_{next_status}", "ReturnOperations", msg, status="OK" if next_status != "REJECTED" else "WARN")
            self.amazon.notify_customer(
                rma["customer_email"],
                rma["order_number"],
                f"Return Update ({rma['rma_number']}): {next_status.replace('_', ' ').title()}",
                msg,
            )
            return dict(conn.execute("SELECT * FROM return_requests WHERE id = ?", (return_id,)).fetchone())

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
                {**dict(ev), "metadata": json.loads(ev["metadata_json"] or "{}")}
                for ev in conn.execute(
                    "SELECT * FROM order_events WHERE order_id = ? ORDER BY id ASC", (order_id,)
                ).fetchall()
            ]
            order["events"] = events
            return order
