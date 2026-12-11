"""FastAPI application and REST API endpoints for SmartShopping."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.analytics import build_analytics_dashboard, export_ledger_csv
from app.config import APP_VERSION, BASE_DIR, CATEGORY_REFERRAL_FEES, RETAILERS
from app.connectors.mock_amazon import MockAmazonStoreConnector
from app.connectors.mock_retailers import MockRetailerConnector
from app.database import Database, utc_now_iso
from app.models import (
    CustomerOrderCreateRequest,
    ListingPublishRequest,
    ListingUpdateRequest,
    MorningPickToggleRequest,
    OrderActionRequest,
    PriceEvaluateRequest,
    ProductCreateRequest,
    QuoteCreateRequest,
    RandomOrderSimulateRequest,
    SettingsUpdateRequest,
)
from app.orchestrator import FulfillmentOrchestrator
from app.pricing import analyze_product_pricing, compute_landed_cost, evaluate_margin, round2


def create_app(db_path: Path | str | None = None) -> FastAPI:
    app = FastAPI(
        title="SmartShopping — Multi-Retailer Arbitrage & Automated Amazon Fulfillment Portal",
        version=APP_VERSION,
        description="Compare prices across Canadian retailers, decide your Amazon listing price with smart margin suggestions, and automate cheapest-supplier order fulfillment with full end-to-end traceability.",
    )

    db = Database(db_path=db_path)
    retailer_connector = MockRetailerConnector()
    amazon_connector = MockAmazonStoreConnector()
    orchestrator = FulfillmentOrchestrator(db, retailer_connector, amazon_connector)

    app.state.db = db
    app.state.orchestrator = orchestrator
    app.state.amazon = amazon_connector

    app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
    templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

    # ==================== HELPERS ====================

    def _enrich_product(conn: Any, product: dict[str, Any], settings: dict[str, Any]) -> dict[str, Any]:
        quotes = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM retailer_quotes WHERE product_id = ?", (product["id"],)
            ).fetchall()
        ]
        listing_row = conn.execute(
            "SELECT * FROM amazon_listings WHERE product_id = ?", (product["id"],)
        ).fetchone()
        history_rows = [
            dict(r)
            for r in conn.execute(
                "SELECT retailer_id, landed_cost, recorded_at FROM price_history WHERE product_id = ? ORDER BY recorded_at ASC",
                (product["id"],),
            ).fetchall()
        ]
        pricing = analyze_product_pricing(quotes, product["category"], settings)

        listing = dict(listing_row) if listing_row else None
        if listing and pricing["cheapest"]:
            listing["current_metrics"] = evaluate_margin(
                listing_price=float(listing["amazon_price"]),
                supplier_landed_cost=float(pricing["cheapest"]["landed_cost"]),
                category=product["category"],
                settings=settings,
            )
            listing["cheapest_supplier_name"] = pricing["cheapest"]["retailer_name"]
            listing["cheapest_landed_cost"] = pricing["cheapest"]["landed_cost"]

        return {
            **product,
            "morning_pick": bool(product["morning_pick"]),
            "pricing": pricing,
            "listing": listing,
            "price_history": history_rows[-40:],
        }

    # ==================== UI ROUTE ====================

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request) -> HTMLResponse:
        return templates.TemplateResponse(request, "index.html", {"app_version": APP_VERSION})

    # ==================== METADATA & SETTINGS ====================

    @app.get("/api/meta")
    def get_meta() -> dict[str, Any]:
        return {
            "version": APP_VERSION,
            "retailers": list(RETAILERS.values()),
            "categories": [
                {"name": name, "referral_fee_pct": fee}
                for name, fee in CATEGORY_REFERRAL_FEES.items()
            ],
            "settings": db.get_settings(),
        }

    @app.get("/api/settings")
    def get_settings() -> dict[str, Any]:
        return db.get_settings()

    @app.put("/api/settings")
    def update_settings(payload: SettingsUpdateRequest) -> dict[str, Any]:
        raw = payload.model_dump(exclude_none=True, exclude={"extra"})
        raw.update(payload.extra)
        return db.update_settings(raw)

    # ==================== MORNING SOURCING & PRODUCTS ====================

    @app.get("/api/products")
    def list_products(
        category: str | None = None,
        search: str | None = None,
        morning_only: bool = False,
        listed_only: bool = False,
    ) -> list[dict[str, Any]]:
        settings = db.get_settings()
        with db.connect() as conn:
            clauses: list[str] = []
            params: list[Any] = []
            if category and category != "ALL":
                clauses.append("category = ?")
                params.append(category)
            if morning_only:
                clauses.append("morning_pick = 1")
            if search:
                clauses.append("(LOWER(name) LIKE ? OR LOWER(brand) LIKE ? OR LOWER(sku) LIKE ?)")
                like = f"%{search.strip().lower()}%"
                params.extend([like, like, like])

            sql = "SELECT * FROM products"
            if clauses:
                sql += " WHERE " + " AND ".join(clauses)
            sql += " ORDER BY morning_pick DESC, id ASC"

            products = [dict(r) for r in conn.execute(sql, params).fetchall()]
            enriched = [_enrich_product(conn, p, settings) for p in products]

        if listed_only:
            enriched = [p for p in enriched if p["listing"] and p["listing"]["status"] == "ACTIVE"]
        return enriched

    @app.get("/api/products/{product_id}")
    def get_product(product_id: int) -> dict[str, Any]:
        settings = db.get_settings()
        with db.connect() as conn:
            row = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Product not found.")
            return _enrich_product(conn, dict(row), settings)

    @app.post("/api/products", status_code=201)
    def create_product(payload: ProductCreateRequest) -> dict[str, Any]:
        now = utc_now_iso()
        settings = db.get_settings()
        with db.connect() as conn:
            existing = conn.execute("SELECT id FROM products WHERE sku = ?", (payload.sku.strip(),)).fetchone()
            if existing:
                raise HTTPException(status_code=409, detail=f"SKU '{payload.sku}' already exists.")
            cur = conn.execute(
                """
                INSERT INTO products (sku, name, brand, category, upc, description, morning_pick, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    payload.sku.strip().upper(),
                    payload.name.strip(),
                    payload.brand.strip(),
                    payload.category.strip(),
                    payload.upc.strip(),
                    payload.description.strip(),
                    1 if payload.morning_pick else 0,
                    now,
                    now,
                ),
            )
            pid = int(cur.lastrowid)

            for q in payload.quotes:
                if q.retailer_id not in RETAILERS:
                    raise HTTPException(status_code=400, detail=f"Unknown retailer_id: {q.retailer_id}")
                url = q.product_url or f"https://www.{RETAILERS[q.retailer_id]['domain']}/p/{payload.sku.lower()}"
                conn.execute(
                    """
                    INSERT INTO retailer_quotes
                        (product_id, retailer_id, unit_price, shipping_fee, in_stock, delivery_days, product_url, last_checked_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (pid, q.retailer_id, round2(q.unit_price), round2(q.shipping_fee), 1 if q.in_stock else 0, q.delivery_days, url, now),
                )
                conn.execute(
                    "INSERT INTO price_history (product_id, retailer_id, landed_cost, recorded_at) VALUES (?, ?, ?, ?)",
                    (pid, q.retailer_id, compute_landed_cost(q.unit_price, q.shipping_fee), now),
                )

            row = dict(conn.execute("SELECT * FROM products WHERE id = ?", (pid,)).fetchone())
            return _enrich_product(conn, row, settings)

    @app.put("/api/products/{product_id}/morning-pick")
    def toggle_morning_pick(product_id: int, payload: MorningPickToggleRequest) -> dict[str, Any]:
        settings = db.get_settings()
        with db.connect() as conn:
            row = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Product not found.")
            conn.execute(
                "UPDATE products SET morning_pick = ?, updated_at = ? WHERE id = ?",
                (1 if payload.morning_pick else 0, utc_now_iso(), product_id),
            )
            updated = dict(conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone())
            return _enrich_product(conn, updated, settings)

    @app.post("/api/products/{product_id}/quotes")
    def upsert_quote(product_id: int, payload: QuoteCreateRequest) -> dict[str, Any]:
        if payload.retailer_id not in RETAILERS:
            raise HTTPException(status_code=400, detail=f"Unknown retailer_id '{payload.retailer_id}'.")
        now = utc_now_iso()
        settings = db.get_settings()
        with db.connect() as conn:
            row = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Product not found.")
            url = payload.product_url or f"https://www.{RETAILERS[payload.retailer_id]['domain']}/p/{row['sku'].lower()}"
            conn.execute(
                """
                INSERT INTO retailer_quotes
                    (product_id, retailer_id, unit_price, shipping_fee, in_stock, delivery_days, product_url, last_checked_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(product_id, retailer_id) DO UPDATE SET
                    unit_price = excluded.unit_price,
                    shipping_fee = excluded.shipping_fee,
                    in_stock = excluded.in_stock,
                    delivery_days = excluded.delivery_days,
                    product_url = excluded.product_url,
                    last_checked_at = excluded.last_checked_at
                """,
                (
                    product_id,
                    payload.retailer_id,
                    round2(payload.unit_price),
                    round2(payload.shipping_fee),
                    1 if payload.in_stock else 0,
                    payload.delivery_days,
                    url,
                    now,
                ),
            )
            conn.execute(
                "INSERT INTO price_history (product_id, retailer_id, landed_cost, recorded_at) VALUES (?, ?, ?, ?)",
                (product_id, payload.retailer_id, compute_landed_cost(payload.unit_price, payload.shipping_fee), now),
            )
            updated = dict(conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone())
            return _enrich_product(conn, updated, settings)

    @app.post("/api/pricing/evaluate")
    def evaluate_custom_price(payload: PriceEvaluateRequest) -> dict[str, Any]:
        settings = db.get_settings()
        with db.connect() as conn:
            row = conn.execute("SELECT * FROM products WHERE id = ?", (payload.product_id,)).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Product not found.")
            product = dict(row)
            quotes = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM retailer_quotes WHERE product_id = ?", (product["id"],)
                ).fetchall()
            ]
        pricing = analyze_product_pricing(quotes, product["category"], settings)
        if not pricing["cheapest"]:
            raise HTTPException(status_code=400, detail="Product has no retailer quotes yet.")
        metrics = evaluate_margin(
            listing_price=payload.listing_price,
            supplier_landed_cost=pricing["cheapest"]["landed_cost"],
            category=product["category"],
            settings=settings,
        )
        return {
            "product_id": product["id"],
            "cheapest_supplier": pricing["cheapest"]["retailer_name"],
            "cheapest_landed_cost": pricing["cheapest"]["landed_cost"],
            "market_min": pricing["min_price"],
            "market_max": pricing["max_price"],
            "metrics": metrics,
        }

    @app.post("/api/scan/morning")
    def trigger_morning_scan() -> dict[str, Any]:
        return orchestrator.run_morning_price_scan()

    # ==================== AMAZON STORE LISTINGS ====================

    @app.get("/api/listings")
    def list_amazon_listings() -> list[dict[str, Any]]:
        settings = db.get_settings()
        with db.connect() as conn:
            rows = conn.execute(
                """
                SELECT l.*, p.sku, p.name AS product_name, p.brand, p.category
                FROM amazon_listings l
                JOIN products p ON p.id = l.product_id
                ORDER BY CASE l.status WHEN 'ACTIVE' THEN 0 WHEN 'PAUSED' THEN 1 ELSE 2 END, l.updated_at DESC
                """
            ).fetchall()
            quotes_all = [dict(r) for r in conn.execute("SELECT * FROM retailer_quotes").fetchall()]
            order_stats = {
                r["listing_id"]: dict(r)
                for r in conn.execute(
                    """
                    SELECT listing_id, COUNT(*) AS order_count, COALESCE(SUM(net_profit), 0) AS total_profit
                    FROM orders
                    WHERE status IN ('CUSTOMER_CONFIRMED', 'IN_TRANSIT', 'OUT_FOR_DELIVERY', 'DELIVERED')
                    GROUP BY listing_id
                    """
                ).fetchall()
            }

        quotes_by_pid: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for q in quotes_all:
            quotes_by_pid[q["product_id"]].append(q)

        result: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            item["auto_fulfill"] = bool(item["auto_fulfill"])
            pricing = analyze_product_pricing(quotes_by_pid[item["product_id"]], item["category"], settings)
            cheapest = pricing["cheapest"]
            item["cheapest_supplier"] = cheapest["retailer_name"] if cheapest else "None"
            item["cheapest_landed_cost"] = cheapest["landed_cost"] if cheapest else 0.0
            item["market_max"] = pricing["max_price"]
            item["in_stock_suppliers"] = pricing["in_stock_count"]
            item["metrics"] = (
                evaluate_margin(float(item["amazon_price"]), float(cheapest["landed_cost"]), item["category"], settings)
                if cheapest
                else None
            )
            stats = order_stats.get(item["id"], {"order_count": 0, "total_profit": 0.0})
            item["orders_fulfilled"] = int(stats["order_count"])
            item["realized_profit"] = round2(float(stats["total_profit"]))
            result.append(item)
        return result

    @app.post("/api/listings/publish", status_code=201)
    def publish_amazon_listing(payload: ListingPublishRequest) -> dict[str, Any]:
        settings = db.get_settings()
        now = utc_now_iso()
        with db.connect() as conn:
            prod_row = conn.execute("SELECT * FROM products WHERE id = ?", (payload.product_id,)).fetchone()
            if not prod_row:
                raise HTTPException(status_code=404, detail="Product not found.")
            product = dict(prod_row)
            quotes = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM retailer_quotes WHERE product_id = ?", (product["id"],)
                ).fetchall()
            ]
            pricing = analyze_product_pricing(quotes, product["category"], settings)
            if not pricing["cheapest"]:
                raise HTTPException(status_code=400, detail="Cannot list product with no supplier quotes.")

            cheapest_cost = float(pricing["cheapest"]["landed_cost"])
            drift_pct = float(settings.get("max_price_drift_pct", 6.0))
            max_cost = round2(payload.max_supplier_cost or (cheapest_cost * (1.0 + drift_pct / 100.0)))
            min_margin = round2(
                payload.min_margin_pct
                if payload.min_margin_pct is not None
                else float(settings.get("default_min_margin_pct", 12.0))
            )

            existing = conn.execute(
                "SELECT * FROM amazon_listings WHERE product_id = ?", (product["id"],)
            ).fetchone()

            if existing:
                asin = existing["asin"]
                conn.execute(
                    """
                    UPDATE amazon_listings
                    SET amazon_price = ?, max_supplier_cost = ?, min_margin_pct = ?,
                        auto_fulfill = ?, status = 'ACTIVE', notes = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        round2(payload.amazon_price),
                        max_cost,
                        min_margin,
                        1 if payload.auto_fulfill else 0,
                        payload.notes,
                        now,
                        existing["id"],
                    ),
                )
                listing_id = int(existing["id"])
            else:
                asin = amazon_connector.publish_listing(
                    product,
                    round2(payload.amazon_price),
                    str(settings.get("amazon_seller_id", "MOCK-SELLER")),
                )
                cur = conn.execute(
                    """
                    INSERT INTO amazon_listings
                        (product_id, asin, amazon_price, max_supplier_cost, min_margin_pct, auto_fulfill, status, notes, listed_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, 'ACTIVE', ?, ?, ?)
                    """,
                    (
                        product["id"],
                        asin,
                        round2(payload.amazon_price),
                        max_cost,
                        min_margin,
                        1 if payload.auto_fulfill else 0,
                        payload.notes or "Listed from SmartShopping Morning Sourcing Portal",
                        now,
                        now,
                    ),
                )
                listing_id = int(cur.lastrowid)

            listing = dict(conn.execute("SELECT * FROM amazon_listings WHERE id = ?", (listing_id,)).fetchone())
            listing["auto_fulfill"] = bool(listing["auto_fulfill"])
            listing["metrics"] = evaluate_margin(
                float(listing["amazon_price"]), cheapest_cost, product["category"], settings
            )
            return listing

    @app.patch("/api/listings/{listing_id}")
    def update_amazon_listing(listing_id: int, payload: ListingUpdateRequest) -> dict[str, Any]:
        with db.connect() as conn:
            row = conn.execute("SELECT * FROM amazon_listings WHERE id = ?", (listing_id,)).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Listing not found.")

            updates: list[str] = []
            params: list[Any] = []
            if payload.amazon_price is not None:
                updates.append("amazon_price = ?")
                params.append(round2(payload.amazon_price))
            if payload.status is not None:
                updates.append("status = ?")
                params.append(payload.status)
            if payload.max_supplier_cost is not None:
                updates.append("max_supplier_cost = ?")
                params.append(round2(payload.max_supplier_cost))
            if payload.min_margin_pct is not None:
                updates.append("min_margin_pct = ?")
                params.append(round2(payload.min_margin_pct))
            if payload.auto_fulfill is not None:
                updates.append("auto_fulfill = ?")
                params.append(1 if payload.auto_fulfill else 0)
            if payload.notes is not None:
                updates.append("notes = ?")
                params.append(payload.notes)

            if updates:
                updates.append("updated_at = ?")
                params.append(utc_now_iso())
                params.append(listing_id)
                conn.execute(f"UPDATE amazon_listings SET {', '.join(updates)} WHERE id = ?", params)

            updated = dict(conn.execute("SELECT * FROM amazon_listings WHERE id = ?", (listing_id,)).fetchone())
            updated["auto_fulfill"] = bool(updated["auto_fulfill"])
            return updated

    # ==================== ORDERS & END-TO-END FULFILLMENT ====================

    @app.get("/api/orders")
    def list_orders(status: str | None = None) -> list[dict[str, Any]]:
        with db.connect() as conn:
            if status and status != "ALL":
                rows = conn.execute(
                    "SELECT * FROM orders WHERE status = ? ORDER BY id DESC", (status,)
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM orders ORDER BY id DESC").fetchall()
            return [dict(r) for r in rows]

    @app.get("/api/orders/{order_id}")
    def get_order_detail(order_id: int) -> dict[str, Any]:
        try:
            return orchestrator.get_order_detail(order_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/orders", status_code=201)
    def create_customer_order(payload: CustomerOrderCreateRequest) -> dict[str, Any]:
        try:
            return orchestrator.process_customer_order(**payload.model_dump())
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/orders/simulate", status_code=201)
    def simulate_order(payload: RandomOrderSimulateRequest) -> dict[str, Any]:
        try:
            return orchestrator.simulate_random_order(
                listing_id=payload.listing_id,
                simulate_primary_supplier_failure=payload.simulate_primary_supplier_failure,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/orders/{order_id}/action")
    def order_action(order_id: int, payload: OrderActionRequest) -> dict[str, Any]:
        try:
            return orchestrator.perform_order_action(order_id, payload.action, payload.note)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # ==================== ANALYTICS & EXPORTS ====================

    @app.get("/api/analytics")
    def get_analytics() -> dict[str, Any]:
        return build_analytics_dashboard(db)

    @app.get("/api/exports/ledger.csv", response_class=PlainTextResponse)
    def download_ledger_csv() -> PlainTextResponse:
        csv_text = export_ledger_csv(db)
        return PlainTextResponse(
            content=csv_text,
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="smartshopping-ledger.csv"'},
        )

    return app


app = create_app()
