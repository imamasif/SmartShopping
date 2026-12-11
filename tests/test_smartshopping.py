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
