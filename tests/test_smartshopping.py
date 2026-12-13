"""End-to-end automated test suite for SmartShopping."""

from __future__ import annotations

from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from app.config import DEFAULT_SETTINGS
from app.main import create_app
from app.pricing import analyze_product_pricing, evaluate_margin


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    db_file = tmp_path / "test_smartshopping.db"
    app = create_app(db_path=db_file)
    return TestClient(app)


def test_pricing_engine_margin_and_tiers() -> None:
    quotes = [
        {"id": 1, "retailer_id": "superstore", "unit_price": 42.99, "shipping_fee": 0.0, "in_stock": 1, "delivery_days": 2},
        {"id": 2, "retailer_id": "walmart_ca", "unit_price": 44.97, "shipping_fee": 0.0, "in_stock": 1, "delivery_days": 2},
        {"id": 3, "retailer_id": "shoppers_drug_mart", "unit_price": 56.99, "shipping_fee": 0.0, "in_stock": 1, "delivery_days": 2},
    ]
    analysis = analyze_product_pricing(quotes, "Baby & Diapers", DEFAULT_SETTINGS)

    assert analysis["min_price"] == 42.99
    assert analysis["max_price"] == 56.99
    assert analysis["spread_cad"] == 14.0
    assert analysis["cheapest"]["retailer_id"] == "superstore"
    assert analysis["opportunity_score"] > 40
    assert len(analysis["suggestions"]) == 3
    # Tiers should be monotonically non-decreasing in price
    prices = [s["listing_price"] for s in analysis["suggestions"]]
    assert prices[0] <= prices[1] <= prices[2]
    # Every tier must yield positive profit
    assert all(s["net_profit"] > 0 for s in analysis["suggestions"])

    eval_res = evaluate_margin(62.99, 42.99, "Baby & Diapers", DEFAULT_SETTINGS, quantity=2)
    assert eval_res["gross_revenue"] == 125.98
    assert eval_res["supplier_landed_cost"] == 85.98
    assert eval_res["net_profit"] > 15.0
    assert eval_res["viability"] in ("HEALTHY", "STRONG")


def test_homepage_and_metadata(client: TestClient) -> None:
    res = client.get("/")
    assert res.status_code == 200
    assert "SmartShopping" in res.text

    meta = client.get("/api/meta").json()
    assert len(meta["retailers"]) == 7
    assert len(meta["categories"]) == 7
    assert meta["settings"]["mode"] == "mock"


def test_add_product_quote_and_publish_listing(client: TestClient) -> None:
    create_res = client.post(
        "/api/products",
        json={
            "sku": "SS-TEST-HUG-01",
            "name": "Huggies Little Movers Size 4 (132 ct)",
            "brand": "Huggies",
            "category": "Baby & Diapers",
            "morning_pick": True,
            "quotes": [
                {"retailer_id": "walmart_ca", "unit_price": 41.97, "shipping_fee": 0.0, "in_stock": True, "delivery_days": 2},
                {"retailer_id": "shoppers_drug_mart", "unit_price": 54.99, "shipping_fee": 0.0, "in_stock": True, "delivery_days": 2},
            ],
        },
    )
    assert create_res.status_code == 201
    product = create_res.json()
    assert product["pricing"]["cheapest"]["retailer_id"] == "walmart_ca"
    assert product["pricing"]["min_price"] == 41.97

    # Add a cheaper quote at Superstore -> cheapest should flip
    q_res = client.post(
        f"/api/products/{product['id']}/quotes",
        json={"retailer_id": "superstore", "unit_price": 39.50, "shipping_fee": 0.0, "in_stock": True, "delivery_days": 2},
    )
    assert q_res.status_code == 200
    updated_product = q_res.json()
    assert updated_product["pricing"]["cheapest"]["retailer_id"] == "superstore"
    assert updated_product["pricing"]["min_price"] == 39.50

    # Publish to Amazon Store
    pub_res = client.post(
        "/api/listings/publish",
        json={
            "product_id": product["id"],
            "amazon_price": 59.99,
            "max_supplier_cost": 45.00,
            "min_margin_pct": 12.0,
            "auto_fulfill": True,
        },
    )
    assert pub_res.status_code == 201
    listing = pub_res.json()
    assert listing["status"] == "ACTIVE"
    assert listing["asin"].startswith("B0S")
    assert listing["metrics"]["net_profit"] > 8.0


def test_end_to_end_order_fulfillment_and_tracking(client: TestClient) -> None:
    listings = client.get("/api/listings").json()
    pampers_listing = next(l for l in listings if l["sku"] == "SS-PAM-SW4-150")

    order_res = client.post(
        "/api/orders",
        json={
            "listing_id": pampers_listing["id"],
            "quantity": 2,
            "customer_name": "Jordan Lee",
            "customer_email": "jordan.lee@example.ca",
            "shipping_street": "100 Queen St W",
            "shipping_city": "Toronto",
            "shipping_province": "ON",
            "shipping_postal_code": "M5H 2N2",
            "payment_method_label": "Visa •••• 4242",
        },
    )
    assert order_res.status_code == 201
    order = order_res.json()
    assert order["status"] == "CUSTOMER_CONFIRMED"
    assert order["payment_status"] == "CAPTURED"
    assert order["supplier_retailer_id"] == "superstore"
    assert order["supplier_po_id"] != ""
    assert order["tracking_number"] != ""
    assert order["customer_total_paid"] == 125.98
    assert order["supplier_total_cost"] == 85.98
    assert order["net_profit"] > 15.0
    assert order["customer_notified"] == 1
    assert len(order["events"]) >= 4

    # Advance carrier tracking all the way to DELIVERED
    for expected_status in ("IN_TRANSIT", "OUT_FOR_DELIVERY", "DELIVERED"):
        act = client.post(f"/api/orders/{order['id']}/action", json={"action": "advance_tracking"})
        assert act.status_code == 200
        assert act.json()["status"] == expected_status


def test_automatic_supplier_failover_when_cheapest_fails(client: TestClient) -> None:
    listings = client.get("/api/listings").json()
    pampers_listing = next(l for l in listings if l["sku"] == "SS-PAM-SW4-150")

    order_res = client.post(
        "/api/orders",
        json={
            "listing_id": pampers_listing["id"],
            "quantity": 1,
            "customer_name": "Alex Rivera",
            "customer_email": "alex.rivera@example.ca",
            "shipping_street": "500 Burrard St",
            "shipping_city": "Vancouver",
            "shipping_province": "BC",
            "shipping_postal_code": "V6C 2X8",
            "payment_method_label": "Mastercard •••• 8819",
            "simulate_primary_supplier_failure": True,
        },
    )
    assert order_res.status_code == 201
    order = order_res.json()
    # Cheapest (superstore $42.99) failed -> must automatically fall back to 2nd cheapest (walmart_ca $44.97)
    assert order["status"] == "CUSTOMER_CONFIRMED"
    assert order["supplier_retailer_id"] == "walmart_ca"
    assert any(ev["stage"] == "SUPPLIER_FAILOVER" for ev in order["events"])


def test_guardrail_holds_order_without_charging_customer_when_margin_violated(client: TestClient) -> None:
    # Create a tight-margin product where cheapest supplier violates min margin ceiling
    prod = client.post(
        "/api/products",
        json={
            "sku": "SS-GUARD-01",
            "name": "Tight Margin Test Item",
            "brand": "TestBrand",
            "category": "Tools & Home Improvement",
            "quotes": [
                {"retailer_id": "home_depot", "unit_price": 50.00, "shipping_fee": 0.0, "in_stock": True, "delivery_days": 2},
            ],
        },
    ).json()

    listing = client.post(
        "/api/listings/publish",
        json={
            "product_id": prod["id"],
            "amazon_price": 55.00,
            "max_supplier_cost": 40.00,  # Lower than $50 supplier cost -> must trigger guardrail!
            "min_margin_pct": 15.0,
            "auto_fulfill": True,
        },
    ).json()

    order = client.post(
        "/api/orders",
        json={
            "listing_id": listing["id"],
            "quantity": 1,
            "customer_name": "Sam Guard",
            "customer_email": "sam.guard@example.ca",
            "shipping_street": "10 Main St",
            "shipping_city": "Ottawa",
            "shipping_province": "ON",
            "shipping_postal_code": "K1A 0B1",
            "payment_method_label": "Visa •••• 1111",
        },
    ).json()

    assert order["status"] == "NEEDS_REVIEW"
    assert order["payment_status"] == "AUTHORIZED"  # Customer NOT charged!
    assert order["supplier_po_id"] == ""

    # Operator can cancel & release payment hold cleanly
    cancelled = client.post(
        f"/api/orders/{order['id']}/action",
        json={"action": "cancel_and_refund", "note": "Supplier price spiked above ceiling"},
    ).json()
    assert cancelled["status"] == "CANCELLED"
    assert cancelled["payment_status"] == "VOIDED"


def test_morning_scan_analytics_and_csv_export(client: TestClient) -> None:
    scan = client.post("/api/scan/morning")
    assert scan.status_code == 200
    assert scan.json()["products_scanned"] >= 12

    analytics = client.get("/api/analytics").json()
    assert analytics["kpis"]["gross_revenue"] > 0
    assert analytics["kpis"]["net_profit"] > 0
    assert len(analytics["by_retailer"]) > 0
    assert len(analytics["top_skus"]) > 0

    csv_res = client.get("/api/exports/ledger.csv")
    assert csv_res.status_code == 200
    assert "order_number,amazon_order_id" in csv_res.text


def test_storefront_show_hide_and_media_sync(client: TestClient) -> None:
    shop_page = client.get("/shop")
    assert shop_page.status_code == 200
    assert "SmartShopping" in shop_page.text

    catalog_before = client.get("/api/storefront/catalog").json()
    assert len(catalog_before["items"]) >= 7
    pampers = next(it for it in catalog_before["items"] if it["sku"] == "SS-PAM-SW4-150")
    assert pampers["image_url"].startswith("https://")
    assert pampers["video_url"] != ""

    # Admin updates source image & video -> immediately reflects on live website
    media_res = client.put(
        f"/api/products/{pampers['product_id']}/media",
        json={
            "image_url": "https://cdn.example.ca/pampers-real.jpg",
            "gallery_images": ["https://cdn.example.ca/pampers-real.jpg", "https://cdn.example.ca/pampers-side.jpg"],
            "video_url": "https://cdn.example.ca/pampers-demo.mp4",
        },
    )
    assert media_res.status_code == 200

    # Admin hides item from live website -> disappears from customer storefront
    hide_res = client.patch(f"/api/listings/{pampers['listing_id']}", json={"show_on_website": False})
    assert hide_res.status_code == 200
    assert hide_res.json()["show_on_website"] is False

    catalog_hidden = client.get("/api/storefront/catalog").json()
    assert all(it["listing_id"] != pampers["listing_id"] for it in catalog_hidden["items"])

    # Admin shows item again -> reappears with updated real media
    show_res = client.patch(f"/api/listings/{pampers['listing_id']}", json={"show_on_website": True})
    assert show_res.status_code == 200
    catalog_shown = client.get("/api/storefront/catalog").json()
    restored = next(it for it in catalog_shown["items"] if it["listing_id"] == pampers["listing_id"])
    assert restored["image_url"] == "https://cdn.example.ca/pampers-real.jpg"
    assert restored["video_url"] == "https://cdn.example.ca/pampers-demo.mp4"


def test_cart_wishlist_price_alert_and_multi_item_checkout(client: TestClient) -> None:
    sid = "pytest-shopper-1"
    catalog = client.get("/api/storefront/catalog").json()["items"]
    item_a, item_b = catalog[0], catalog[1]

    # Wishlist toggle on / off / on
    w1 = client.post("/api/storefront/wishlist/toggle", json={"session_id": sid, "listing_id": item_a["listing_id"]}).json()
    assert w1["saved"] is True
    assert len(w1["items"]) == 1

    # Price Alert set below current price -> ACTIVE, then Admin lowers price -> TRIGGERED!
    target_p = round(item_a["price"] - 4.0, 2)
    alert = client.post(
        "/api/storefront/alerts",
        json={
            "session_id": sid,
            "listing_id": item_a["listing_id"],
            "customer_email": "buyer@example.ca",
            "target_price": target_p,
        },
    ).json()
    assert alert["status"] == "ACTIVE"

    patch_res = client.patch(f"/api/listings/{item_a['listing_id']}", json={"amazon_price": target_p}).json()
    assert patch_res["alerts_triggered"] >= 1

    alerts_after = client.get(f"/api/storefront/alerts?session_id={sid}").json()
    assert alerts_after[0]["status"] == "TRIGGERED"
    assert alerts_after[0]["triggered_price"] == target_p

    # Shopping Cart + / - steppers
    c1 = client.put("/api/storefront/cart", json={"session_id": sid, "listing_id": item_a["listing_id"], "quantity": 2}).json()
    assert c1["total_quantity"] == 2
    c2 = client.put("/api/storefront/cart", json={"session_id": sid, "listing_id": item_b["listing_id"], "quantity": 1}).json()
    assert c2["total_quantity"] == 3
    c3 = client.put("/api/storefront/cart", json={"session_id": sid, "listing_id": item_a["listing_id"], "quantity": 1}).json()
    assert c3["total_quantity"] == 2

    # Multi-item storefront checkout with SMART5 promo code
    checkout = client.post(
        "/api/storefront/checkout",
        json={
            "session_id": sid,
            "customer_name": "Maya Patel",
            "customer_email": "maya.patel@example.ca",
            "shipping_street": "145 Front St W",
            "shipping_city": "Toronto",
            "shipping_province": "ON",
            "shipping_postal_code": "M5J 2L7",
            "card_brand": "Visa",
            "card_last4": "4242",
            "promo_code": "SMART5",
        },
    )
    assert checkout.status_code == 201
    receipt = checkout.json()
    assert len(receipt["orders"]) == 2
    assert receipt["promo_discount"] > 0
    assert receipt["tax_amount"] > 0
    assert receipt["grand_total"] > 0

    # Cart should now be empty
    empty_cart = client.get(f"/api/storefront/cart?session_id={sid}").json()
    assert empty_cart["total_quantity"] == 0


def test_smart_return_margin_and_full_rma_lifecycle(client: TestClient) -> None:
    orders = client.get("/api/storefront/orders").json()
    pampers_order = next(o for o in orders if o["sku"] == "SS-PAM-SW4-150")
    pol = pampers_order["return_policy"]

    # Superstore return window is 30d, default buffer is 8d -> customer gets 22d (8d protected margin!)
    assert pol["source_return_window_days"] == 30
    assert pol["customer_return_window_days"] == 22
    assert pol["effective_buffer_days"] == 8
    assert pol["eligible_for_return"] is True

    # Customer initiates easy return
    rma_res = client.post(
        "/api/returns",
        json={
            "order_id": pampers_order["id"],
            "customer_email": pampers_order["customer_email"],
            "reason": "Ordered wrong diaper size",
        },
    )
    assert rma_res.status_code == 201
    rma = rma_res.json()
    assert rma["status"] == "REQUESTED"
    assert rma["buffer_days"] == 8
    assert rma["return_label_code"].startswith("PREPAID-CA-")

    # Admin advances RMA through full protected return margin workflow
    for action, expected in [
        ("approve_label", "APPROVED_LABEL_SENT"),
        ("mark_received_from_customer", "RECEIVED_FROM_CUSTOMER"),
        ("mark_returned_to_source", "RETURNED_TO_SOURCE"),
        ("issue_refund_close", "REFUNDED_CLOSED"),
    ]:
        step = client.post(f"/api/returns/{rma['id']}/action", json={"action": action})
        assert step.status_code == 200
        assert step.json()["status"] == expected

