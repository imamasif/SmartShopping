"""FastAPI application: Admin Control Center (/) + Customer E-Commerce Storefront (/shop) + Full REST API."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.analytics import build_analytics_dashboard, export_ledger_csv
from app.config import (
    APP_VERSION,
    BASE_DIR,
    CATEGORY_REFERRAL_FEES,
    FEATURED_SECTIONS,
    PROVINCE_TAX_RATES,
    RETAILERS,
)
from app.connectors.mock_amazon import MockAmazonStoreConnector
from app.connectors.mock_retailers import MockRetailerConnector
from app.database import Database, utc_now_iso
from app.media import DEFAULT_FALLBACK_IMAGE, extract_media_from_source_url
from app.models import (
    CartUpdateRequest,
    CustomerOrderCreateRequest,
    ListingPublishRequest,
    ListingUpdateRequest,
    MediaExtractRequest,
    MorningPickToggleRequest,
    OrderActionRequest,
    PriceAlertCreateRequest,
    PriceEvaluateRequest,
    ProductCreateRequest,
    ProductMediaUpdateRequest,
    QuoteCreateRequest,
    RandomOrderSimulateRequest,
    ReturnActionRequest,
    ReturnRequestCreate,
    SettingsUpdateRequest,
    StorefrontCheckoutRequest,
    WishlistToggleRequest,
)
from app.orchestrator import FulfillmentOrchestrator
from app.pricing import analyze_product_pricing, compute_landed_cost, evaluate_margin, round2
from app.returns import calculate_return_policy


def _parse_json_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        val = json.loads(raw)
        return val if isinstance(val, list) else []
    except json.JSONDecodeError:
        return []


def create_app(db_path: Path | str | None = None) -> FastAPI:
    app = FastAPI(
        title="SmartShopping — Storefront & Automated Multi-Retailer Arbitrage Platform",
        version=APP_VERSION,
        description="Complete Mantine-styled customer shopping website + Admin multi-retailer sourcing, pricing, return-margin protection & automated fulfillment portal.",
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

        cheapest_rid = pricing["cheapest"]["retailer_id"] if pricing["cheapest"] else "superstore"
        return_policy = calculate_return_policy(
            retailer_id=cheapest_rid,
            category=product["category"],
            settings=settings,
        )

        listing = dict(listing_row) if listing_row else None
        if listing:
            listing["auto_fulfill"] = bool(listing["auto_fulfill"])
            listing["show_on_website"] = bool(listing["show_on_website"])
            if pricing["cheapest"]:
                listing["current_metrics"] = evaluate_margin(
                    listing_price=float(listing["amazon_price"]),
                    supplier_landed_cost=float(pricing["cheapest"]["landed_cost"]),
                    category=product["category"],
                    settings=settings,
                )
                listing["cheapest_supplier_name"] = pricing["cheapest"]["retailer_name"]
                listing["cheapest_landed_cost"] = pricing["cheapest"]["landed_cost"]

        gallery = _parse_json_list(product.get("gallery_images_json"))
        primary_img = product.get("image_url") or (gallery[0] if gallery else DEFAULT_FALLBACK_IMAGE)
        if not gallery:
            gallery = [primary_img]

        return {
            **product,
            "morning_pick": bool(product["morning_pick"]),
            "image_url": primary_img,
            "gallery_images": gallery,
            "video_url": product.get("video_url") or "",
            "highlights": _parse_json_list(product.get("highlights_json")),
            "pricing": pricing,
            "return_policy": return_policy,
            "listing": listing,
            "price_history": history_rows[-40:],
        }

    # ==================== UI ROUTES ====================

    @app.get("/", response_class=HTMLResponse)
    def admin_portal(request: Request) -> HTMLResponse:
        return templates.TemplateResponse(request, "index.html", {"app_version": APP_VERSION})

    @app.get("/shop", response_class=HTMLResponse)
    def customer_storefront(request: Request) -> HTMLResponse:
        return templates.TemplateResponse(request, "shop.html", {"app_version": APP_VERSION})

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
            "featured_sections": FEATURED_SECTIONS,
            "province_tax_rates": PROVINCE_TAX_RATES,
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

    # ==================== MORNING SOURCING, MEDIA & PRODUCTS ====================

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
        img = payload.image_url.strip() or (payload.gallery_images[0] if payload.gallery_images else DEFAULT_FALLBACK_IMAGE)
        gallery = [u.strip() for u in payload.gallery_images if u.strip()] or [img]
        if img not in gallery:
            gallery.insert(0, img)

        with db.connect() as conn:
            existing = conn.execute("SELECT id FROM products WHERE sku = ?", (payload.sku.strip(),)).fetchone()
            if existing:
                raise HTTPException(status_code=409, detail=f"SKU '{payload.sku}' already exists.")
            cur = conn.execute(
                """
                INSERT INTO products (
                    sku, name, brand, category, upc, description, morning_pick,
                    image_url, gallery_images_json, video_url, highlights_json, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    payload.sku.strip().upper(),
                    payload.name.strip(),
                    payload.brand.strip(),
                    payload.category.strip(),
                    payload.upc.strip(),
                    payload.description.strip(),
                    1 if payload.morning_pick else 0,
                    img,
                    json.dumps(gallery),
                    payload.video_url.strip(),
                    json.dumps([h.strip() for h in payload.highlights if h.strip()]),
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

    @app.put("/api/products/{product_id}/media")
    def update_product_media(product_id: int, payload: ProductMediaUpdateRequest) -> dict[str, Any]:
        settings = db.get_settings()
        with db.connect() as conn:
            row = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Product not found.")
            gallery = [u.strip() for u in payload.gallery_images if u.strip()]
            main_img = payload.image_url.strip() or (gallery[0] if gallery else row["image_url"] or DEFAULT_FALLBACK_IMAGE)
            if main_img and main_img not in gallery:
                gallery.insert(0, main_img)
            highlights_json = (
                json.dumps([h.strip() for h in payload.highlights if h.strip()])
                if payload.highlights is not None
                else row["highlights_json"]
            )
            desc = payload.description.strip() if payload.description is not None else row["description"]

            conn.execute(
                """
                UPDATE products
                SET image_url = ?, gallery_images_json = ?, video_url = ?, highlights_json = ?, description = ?, updated_at = ?
                WHERE id = ?
                """,
                (main_img, json.dumps(gallery), payload.video_url.strip(), highlights_json, desc, utc_now_iso(), product_id),
            )
            updated = dict(conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone())
            return _enrich_product(conn, updated, settings)

    @app.post("/api/media/extract")
    def extract_source_media(payload: MediaExtractRequest) -> dict[str, Any]:
        try:
            return extract_media_from_source_url(payload.source_url)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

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
                    product_id, payload.retailer_id, round2(payload.unit_price), round2(payload.shipping_fee),
                    1 if payload.in_stock else 0, payload.delivery_days, url, now,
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
                for r in conn.execute("SELECT * FROM retailer_quotes WHERE product_id = ?", (product["id"],)).fetchall()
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

    # ==================== AMAZON & WEBSITE LISTINGS (ADMIN CONTROL) ====================

    @app.get("/api/listings")
    def list_amazon_listings() -> list[dict[str, Any]]:
        settings = db.get_settings()
        with db.connect() as conn:
            rows = conn.execute(
                """
                SELECT l.*, p.sku, p.name AS product_name, p.brand, p.category,
                       p.image_url, p.video_url, p.rating, p.review_count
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
            item["show_on_website"] = bool(item["show_on_website"])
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
            item["return_policy"] = calculate_return_policy(
                retailer_id=cheapest["retailer_id"] if cheapest else "superstore",
                category=item["category"],
                settings=settings,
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
                for r in conn.execute("SELECT * FROM retailer_quotes WHERE product_id = ?", (product["id"],)).fetchall()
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

            existing = conn.execute("SELECT * FROM amazon_listings WHERE product_id = ?", (product["id"],)).fetchone()
            if existing:
                conn.execute(
                    """
                    UPDATE amazon_listings
                    SET amazon_price = ?, max_supplier_cost = ?, min_margin_pct = ?,
                        auto_fulfill = ?, show_on_website = ?, featured_section = ?,
                        status = 'ACTIVE', notes = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        round2(payload.amazon_price), max_cost, min_margin,
                        1 if payload.auto_fulfill else 0,
                        1 if payload.show_on_website else 0,
                        payload.featured_section or "Featured Deals",
                        payload.notes, now, existing["id"],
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
                        (product_id, asin, amazon_price, max_supplier_cost, min_margin_pct, auto_fulfill,
                         show_on_website, featured_section, status, notes, listed_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE', ?, ?, ?)
                    """,
                    (
                        product["id"], asin, round2(payload.amazon_price), max_cost, min_margin,
                        1 if payload.auto_fulfill else 0,
                        1 if payload.show_on_website else 0,
                        payload.featured_section or "Featured Deals",
                        payload.notes or "Published to Amazon & Website Storefront",
                        now, now,
                    ),
                )
                listing_id = int(cur.lastrowid)

            listing = dict(conn.execute("SELECT * FROM amazon_listings WHERE id = ?", (listing_id,)).fetchone())
            listing["auto_fulfill"] = bool(listing["auto_fulfill"])
            listing["show_on_website"] = bool(listing["show_on_website"])
            listing["metrics"] = evaluate_margin(
                float(listing["amazon_price"]), cheapest_cost, product["category"], settings
            )

        triggered = orchestrator.evaluate_price_alerts()
        listing["alerts_triggered"] = len(triggered)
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
            if payload.show_on_website is not None:
                updates.append("show_on_website = ?")
                params.append(1 if payload.show_on_website else 0)
            if payload.featured_section is not None:
                updates.append("featured_section = ?")
                params.append(payload.featured_section)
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
            updated["show_on_website"] = bool(updated["show_on_website"])

        triggered = orchestrator.evaluate_price_alerts()
        updated["alerts_triggered"] = len(triggered)
        return updated

    # ==================== CUSTOMER STOREFRONT API (/shop) ====================

    @app.get("/api/storefront/catalog")
    def storefront_catalog(
        category: str | None = None,
        section: str | None = None,
        search: str | None = None,
        sort: str = "featured",
    ) -> dict[str, Any]:
        """Public customer catalog — ONLY shows ACTIVE listings where Admin enabled show_on_website=1."""
        settings = db.get_settings()
        with db.connect() as conn:
            clauses = ["l.status = 'ACTIVE'", "l.show_on_website = 1"]
            params: list[Any] = []
            if category and category != "ALL":
                clauses.append("p.category = ?")
                params.append(category)
            if section and section != "ALL":
                clauses.append("l.featured_section = ?")
                params.append(section)
            if search:
                clauses.append("(LOWER(p.name) LIKE ? OR LOWER(p.brand) LIKE ? OR LOWER(p.category) LIKE ?)")
                like = f"%{search.strip().lower()}%"
                params.extend([like, like, like])

            sql = f"""
                SELECT l.id AS listing_id, l.asin, l.amazon_price AS price, l.featured_section, l.listed_at,
                       p.id AS product_id, p.sku, p.name, p.brand, p.category, p.description,
                       p.image_url, p.gallery_images_json, p.video_url, p.highlights_json, p.rating, p.review_count
                FROM amazon_listings l
                JOIN products p ON p.id = l.product_id
                WHERE {' AND '.join(clauses)}
            """
            rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
            quotes_all = [dict(r) for r in conn.execute("SELECT * FROM retailer_quotes").fetchall()]

        quotes_by_pid: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for q in quotes_all:
            quotes_by_pid[q["product_id"]].append(q)

        items: list[dict[str, Any]] = []
        for r in rows:
            pricing = analyze_product_pricing(quotes_by_pid[r["product_id"]], r["category"], settings)
            cheapest = pricing["cheapest"]
            gallery = _parse_json_list(r.get("gallery_images_json"))
            img = r.get("image_url") or (gallery[0] if gallery else DEFAULT_FALLBACK_IMAGE)
            if not gallery:
                gallery = [img]

            compare_at = round2(max(float(r["price"]) * 1.12, float(pricing["max_price"])))
            savings_cad = round2(max(0.0, compare_at - float(r["price"])))
            savings_pct = int(round((savings_cad / compare_at) * 100.0)) if compare_at > 0 else 0
            ret_pol = calculate_return_policy(
                retailer_id=cheapest["retailer_id"] if cheapest else "superstore",
                category=r["category"],
                settings=settings,
            )

            items.append(
                {
                    "listing_id": r["listing_id"],
                    "product_id": r["product_id"],
                    "asin": r["asin"],
                    "sku": r["sku"],
                    "name": r["name"],
                    "brand": r["brand"],
                    "category": r["category"],
                    "featured_section": r["featured_section"],
                    "description": r["description"],
                    "highlights": _parse_json_list(r.get("highlights_json")),
                    "image_url": img,
                    "gallery_images": gallery,
                    "video_url": r.get("video_url") or "",
                    "rating": float(r["rating"]),
                    "review_count": int(r["review_count"]),
                    "price": round2(float(r["price"])),
                    "compare_at_price": compare_at,
                    "savings_cad": savings_cad,
                    "savings_pct": savings_pct,
                    "in_stock": pricing["in_stock_count"] > 0,
                    "delivery_days": cheapest["delivery_days"] if cheapest else 3,
                    "return_window_days": ret_pol["customer_return_window_days"],
                    "return_badge": ret_pol["policy_badge"],
                    "free_shipping_eligible": float(r["price"]) >= float(settings.get("storefront_free_shipping_threshold", 50.0)),
                }
            )

        if sort == "price_asc":
            items.sort(key=lambda x: x["price"])
        elif sort == "price_desc":
            items.sort(key=lambda x: x["price"], reverse=True)
        elif sort == "rating":
            items.sort(key=lambda x: (x["rating"], x["review_count"]), reverse=True)
        elif sort == "savings":
            items.sort(key=lambda x: x["savings_pct"], reverse=True)

        return {
            "store_name": settings["amazon_store_name"],
            "free_shipping_threshold": float(settings.get("storefront_free_shipping_threshold", 50.0)),
            "flat_shipping": float(settings.get("storefront_flat_shipping", 6.99)),
            "categories": sorted({it["category"] for it in items}),
            "sections": FEATURED_SECTIONS,
            "items": items,
        }

    # --- Shopping Cart ---

    def _get_cart_payload(session_id: str) -> dict[str, Any]:
        settings = db.get_settings()
        with db.connect() as conn:
            rows = conn.execute(
                """
                SELECT c.id, c.listing_id, c.quantity, l.amazon_price AS unit_price, l.asin,
                       p.id AS product_id, p.name, p.brand, p.category, p.image_url, p.sku
                FROM cart_items c
                JOIN amazon_listings l ON l.id = c.listing_id
                JOIN products p ON p.id = l.product_id
                WHERE c.session_id = ? AND l.status = 'ACTIVE' AND l.show_on_website = 1
                ORDER BY c.id ASC
                """,
                (session_id,),
            ).fetchall()

        items = []
        subtotal = 0.0
        total_qty = 0
        for r in rows:
            line = round2(float(r["unit_price"]) * int(r["quantity"]))
            subtotal = round2(subtotal + line)
            total_qty += int(r["quantity"])
            items.append(
                {
                    **dict(r),
                    "image_url": r["image_url"] or DEFAULT_FALLBACK_IMAGE,
                    "line_total": line,
                }
            )

        free_thresh = float(settings.get("storefront_free_shipping_threshold", 50.0))
        flat_ship = float(settings.get("storefront_flat_shipping", 6.99))
        shipping_fee = 0.0 if (subtotal == 0 or subtotal >= free_thresh) else flat_ship
        amount_to_free_shipping = round2(max(0.0, free_thresh - subtotal)) if subtotal > 0 else free_thresh

        return {
            "session_id": session_id,
            "items": items,
            "total_quantity": total_qty,
            "subtotal": subtotal,
            "shipping_fee": shipping_fee,
            "free_shipping_threshold": free_thresh,
            "amount_to_free_shipping": amount_to_free_shipping,
        }

    @app.get("/api/storefront/cart")
    def get_cart(session_id: str) -> dict[str, Any]:
        return _get_cart_payload(session_id)

    @app.put("/api/storefront/cart")
    def set_cart_item(payload: CartUpdateRequest) -> dict[str, Any]:
        with db.connect() as conn:
            if payload.quantity <= 0:
                conn.execute(
                    "DELETE FROM cart_items WHERE session_id = ? AND listing_id = ?",
                    (payload.session_id, payload.listing_id),
                )
            else:
                listing = conn.execute(
                    "SELECT id FROM amazon_listings WHERE id = ? AND status = 'ACTIVE' AND show_on_website = 1",
                    (payload.listing_id,),
                ).fetchone()
                if not listing:
                    raise HTTPException(status_code=404, detail="Item is not available for purchase.")
                conn.execute(
                    """
                    INSERT INTO cart_items (session_id, listing_id, quantity, updated_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(session_id, listing_id) DO UPDATE SET quantity = excluded.quantity, updated_at = excluded.updated_at
                    """,
                    (payload.session_id, payload.listing_id, payload.quantity, utc_now_iso()),
                )
        return _get_cart_payload(payload.session_id)

    @app.delete("/api/storefront/cart/{session_id}")
    def clear_cart(session_id: str) -> dict[str, Any]:
        with db.connect() as conn:
            conn.execute("DELETE FROM cart_items WHERE session_id = ?", (session_id,))
        return _get_cart_payload(session_id)

    @app.post("/api/storefront/checkout", status_code=201)
    def storefront_checkout(payload: StorefrontCheckoutRequest) -> dict[str, Any]:
        try:
            return orchestrator.process_storefront_checkout(
                session_id=payload.session_id,
                customer_name=payload.customer_name,
                customer_email=payload.customer_email,
                shipping_street=payload.shipping_street,
                shipping_city=payload.shipping_city,
                shipping_province=payload.shipping_province,
                shipping_postal_code=payload.shipping_postal_code,
                card_brand=payload.card_brand,
                card_last4=payload.card_last4,
                promo_code=payload.promo_code,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # --- Wishlist ---

    @app.get("/api/storefront/wishlist")
    def get_wishlist(session_id: str) -> list[dict[str, Any]]:
        with db.connect() as conn:
            rows = conn.execute(
                """
                SELECT w.id, w.listing_id, w.created_at, l.amazon_price AS price, l.asin,
                       p.id AS product_id, p.name, p.brand, p.category, p.image_url, p.sku
                FROM wishlists w
                JOIN amazon_listings l ON l.id = w.listing_id
                JOIN products p ON p.id = l.product_id
                WHERE w.session_id = ? AND l.status = 'ACTIVE' AND l.show_on_website = 1
                ORDER BY w.id DESC
                """,
                (session_id,),
            ).fetchall()
            return [{**dict(r), "image_url": r["image_url"] or DEFAULT_FALLBACK_IMAGE} for r in rows]

    @app.post("/api/storefront/wishlist/toggle")
    def toggle_wishlist(payload: WishlistToggleRequest) -> dict[str, Any]:
        with db.connect() as conn:
            existing = conn.execute(
                "SELECT id FROM wishlists WHERE session_id = ? AND listing_id = ?",
                (payload.session_id, payload.listing_id),
            ).fetchone()
            if existing:
                conn.execute("DELETE FROM wishlists WHERE id = ?", (existing["id"],))
                saved = False
            else:
                listing = conn.execute(
                    "SELECT id FROM amazon_listings WHERE id = ? AND status = 'ACTIVE' AND show_on_website = 1",
                    (payload.listing_id,),
                ).fetchone()
                if not listing:
                    raise HTTPException(status_code=404, detail="Listing not available.")
                conn.execute(
                    "INSERT INTO wishlists (session_id, listing_id, created_at) VALUES (?, ?, ?)",
                    (payload.session_id, payload.listing_id, utc_now_iso()),
                )
                saved = True
        return {"saved": saved, "items": get_wishlist(payload.session_id)}

    # --- Price-Threshold Availability Alerts ---

    @app.get("/api/storefront/alerts")
    def list_price_alerts(session_id: str | None = None) -> list[dict[str, Any]]:
        with db.connect() as conn:
            if session_id:
                rows = conn.execute(
                    """
                    SELECT a.*, l.amazon_price AS current_price, p.name AS product_name, p.image_url, p.sku
                    FROM price_alerts a
                    JOIN amazon_listings l ON l.id = a.listing_id
                    JOIN products p ON p.id = a.product_id
                    WHERE a.session_id = ?
                    ORDER BY CASE a.status WHEN 'TRIGGERED' THEN 0 ELSE 1 END, a.id DESC
                    """,
                    (session_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT a.*, l.amazon_price AS current_price, p.name AS product_name, p.image_url, p.sku
                    FROM price_alerts a
                    JOIN amazon_listings l ON l.id = a.listing_id
                    JOIN products p ON p.id = a.product_id
                    ORDER BY CASE a.status WHEN 'TRIGGERED' THEN 0 ELSE 1 END, a.id DESC
                    """
                ).fetchall()
            return [dict(r) for r in rows]

    @app.post("/api/storefront/alerts", status_code=201)
    def create_price_alert(payload: PriceAlertCreateRequest) -> dict[str, Any]:
        now = utc_now_iso()
        with db.connect() as conn:
            row = conn.execute(
                "SELECT id, product_id, amazon_price FROM amazon_listings WHERE id = ? AND status = 'ACTIVE'",
                (payload.listing_id,),
            ).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Active listing not found.")
            cur = conn.execute(
                """
                INSERT INTO price_alerts (session_id, listing_id, product_id, customer_email, target_price, status, created_at)
                VALUES (?, ?, ?, ?, ?, 'ACTIVE', ?)
                """,
                (payload.session_id, payload.listing_id, row["product_id"], payload.customer_email.strip(), round2(payload.target_price), now),
            )
            alert_id = int(cur.lastrowid)

        # Immediately evaluate in case current price already meets customer's threshold
        orchestrator.evaluate_price_alerts()
        with db.connect() as conn:
            created = dict(
                conn.execute(
                    """
                    SELECT a.*, l.amazon_price AS current_price, p.name AS product_name, p.image_url, p.sku
                    FROM price_alerts a
                    JOIN amazon_listings l ON l.id = a.listing_id
                    JOIN products p ON p.id = a.product_id
                    WHERE a.id = ?
                    """,
                    (alert_id,),
                ).fetchone()
            )
        return created

    @app.delete("/api/storefront/alerts/{alert_id}")
    def delete_price_alert(alert_id: int) -> dict[str, Any]:
        with db.connect() as conn:
            conn.execute("DELETE FROM price_alerts WHERE id = ?", (alert_id,))
        return {"deleted": True, "id": alert_id}

    # --- Customer Order Lookup & Easy Returns (RMA with Margin Buffer) ---

    @app.get("/api/storefront/orders")
    def customer_orders_lookup(email: str | None = None) -> list[dict[str, Any]]:
        settings = db.get_settings()
        with db.connect() as conn:
            if email and email.strip():
                rows = conn.execute(
                    "SELECT * FROM orders WHERE LOWER(customer_email) = ? ORDER BY id DESC",
                    (email.strip().lower(),),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM orders ORDER BY id DESC LIMIT 15").fetchall()
            rmas = {
                r["order_id"]: dict(r)
                for r in conn.execute("SELECT * FROM return_requests ORDER BY id DESC").fetchall()
            }

        out = []
        for r in rows:
            o = dict(r)
            pol = calculate_return_policy(
                retailer_id=o["supplier_retailer_id"] or "superstore",
                category=o["category"],
                settings=settings,
                order_date_iso=o["created_at"],
            )
            o["return_policy"] = pol
            o["existing_return"] = rmas.get(o["id"])
            out.append(o)
        return out

    @app.get("/api/returns")
    def list_returns() -> list[dict[str, Any]]:
        with db.connect() as conn:
            rows = conn.execute("SELECT * FROM return_requests ORDER BY id DESC").fetchall()
            return [dict(r) for r in rows]

    @app.post("/api/returns", status_code=201)
    def create_return(payload: ReturnRequestCreate) -> dict[str, Any]:
        try:
            return orchestrator.create_return_request(**payload.model_dump())
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/returns/{return_id}/action")
    def advance_return(return_id: int, payload: ReturnActionRequest) -> dict[str, Any]:
        try:
            return orchestrator.advance_return_request(return_id, payload.action, payload.note)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # ==================== ADMIN ORDERS & END-TO-END FULFILLMENT ====================

    @app.get("/api/orders")
    def list_orders(status: str | None = None) -> list[dict[str, Any]]:
        with db.connect() as conn:
            if status and status != "ALL":
                rows = conn.execute("SELECT * FROM orders WHERE status = ? ORDER BY id DESC", (status,)).fetchall()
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
