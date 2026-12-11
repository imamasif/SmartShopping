"""Business intelligence, KPIs, profit breakdowns, and CSV ledger exports."""

from __future__ import annotations

import csv
import io
from collections import defaultdict
from typing import Any

from app.config import RETAILERS
from app.database import Database
from app.pricing import analyze_product_pricing, round2


FULFILLED_STATUSES = {"CUSTOMER_CONFIRMED", "IN_TRANSIT", "OUT_FOR_DELIVERY", "DELIVERED"}


def build_analytics_dashboard(db: Database) -> dict[str, Any]:
    """Compute executive KPIs, daily P&L series, supplier profit split, category split & top SKUs."""
    settings = db.get_settings()
    with db.connect() as conn:
        orders = [dict(r) for r in conn.execute("SELECT * FROM orders ORDER BY created_at ASC").fetchall()]
        products = [dict(r) for r in conn.execute("SELECT * FROM products").fetchall()]
        quotes = [dict(r) for r in conn.execute("SELECT * FROM retailer_quotes").fetchall()]
        listings = [dict(r) for r in conn.execute("SELECT * FROM amazon_listings").fetchall()]
        last_scan_row = conn.execute("SELECT * FROM scan_runs ORDER BY id DESC LIMIT 1").fetchone()

    quotes_by_product: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for q in quotes:
        quotes_by_product[q["product_id"]].append(q)

    spreads: list[float] = []
    for p in products:
        analysis = analyze_product_pricing(quotes_by_product[p["id"]], p["category"], settings)
        if analysis["spread_pct"] > 0:
            spreads.append(analysis["spread_pct"])

    fulfilled = [o for o in orders if o["status"] in FULFILLED_STATUSES]
    needs_review = [o for o in orders if o["status"] == "NEEDS_REVIEW"]
    cancelled = [o for o in orders if o["status"] == "CANCELLED"]
    active_listings = [l for l in listings if l["status"] == "ACTIVE"]

    gross_revenue = round2(sum(float(o["customer_total_paid"]) for o in fulfilled))
    supplier_spend = round2(sum(float(o["supplier_total_cost"]) for o in fulfilled))
    amazon_fees = round2(sum(float(o["amazon_fee"]) for o in fulfilled))
    overhead_buffers = round2(sum(float(o["overhead_buffer"]) for o in fulfilled))
    net_profit = round2(sum(float(o["net_profit"]) for o in fulfilled))
    avg_margin_pct = round2((net_profit / gross_revenue) * 100.0) if gross_revenue > 0 else 0.0
    roi_pct = round2((net_profit / supplier_spend) * 100.0) if supplier_spend > 0 else 0.0
    success_rate_pct = round2((len(fulfilled) / len(orders)) * 100.0) if orders else 100.0
    avg_spread_pct = round2(sum(spreads) / len(spreads)) if spreads else 0.0

    # Daily P&L series
    daily_map: dict[str, dict[str, float]] = defaultdict(lambda: {"revenue": 0.0, "supplier_cost": 0.0, "net_profit": 0.0, "orders": 0})
    for o in fulfilled:
        day = str(o["created_at"])[:10]
        daily_map[day]["revenue"] = round2(daily_map[day]["revenue"] + float(o["customer_total_paid"]))
        daily_map[day]["supplier_cost"] = round2(daily_map[day]["supplier_cost"] + float(o["supplier_total_cost"]))
        daily_map[day]["net_profit"] = round2(daily_map[day]["net_profit"] + float(o["net_profit"]))
        daily_map[day]["orders"] += 1

    daily_series = [{"date": d, **vals} for d, vals in sorted(daily_map.items())]

    # By Retailer Source
    ret_map: dict[str, dict[str, Any]] = {}
    for o in fulfilled:
        rid = o["supplier_retailer_id"] or "unknown"
        meta = RETAILERS.get(rid, {})
        if rid not in ret_map:
            ret_map[rid] = {
                "retailer_id": rid,
                "retailer_name": o["supplier_retailer_name"] or meta.get("name", rid),
                "color": meta.get("color", "#3b82f6"),
                "orders": 0,
                "revenue": 0.0,
                "supplier_cost": 0.0,
                "net_profit": 0.0,
            }
        ret_map[rid]["orders"] += 1
        ret_map[rid]["revenue"] = round2(ret_map[rid]["revenue"] + float(o["customer_total_paid"]))
        ret_map[rid]["supplier_cost"] = round2(ret_map[rid]["supplier_cost"] + float(o["supplier_total_cost"]))
        ret_map[rid]["net_profit"] = round2(ret_map[rid]["net_profit"] + float(o["net_profit"]))

    by_retailer = sorted(ret_map.values(), key=lambda x: x["net_profit"], reverse=True)

    # By Category
    cat_map: dict[str, dict[str, Any]] = {}
    for o in fulfilled:
        cat = o["category"]
        if cat not in cat_map:
            cat_map[cat] = {"category": cat, "orders": 0, "revenue": 0.0, "net_profit": 0.0}
        cat_map[cat]["orders"] += 1
        cat_map[cat]["revenue"] = round2(cat_map[cat]["revenue"] + float(o["customer_total_paid"]))
        cat_map[cat]["net_profit"] = round2(cat_map[cat]["net_profit"] + float(o["net_profit"]))
    by_category = sorted(cat_map.values(), key=lambda x: x["net_profit"], reverse=True)

    # Top SKUs
    sku_map: dict[str, dict[str, Any]] = {}
    for o in fulfilled:
        sku = o["sku"]
        if sku not in sku_map:
            sku_map[sku] = {
                "sku": sku,
                "product_name": o["product_name"],
                "category": o["category"],
                "units_sold": 0,
                "orders": 0,
                "revenue": 0.0,
                "supplier_cost": 0.0,
                "net_profit": 0.0,
            }
        sku_map[sku]["units_sold"] += int(o["quantity"])
        sku_map[sku]["orders"] += 1
        sku_map[sku]["revenue"] = round2(sku_map[sku]["revenue"] + float(o["customer_total_paid"]))
        sku_map[sku]["supplier_cost"] = round2(sku_map[sku]["supplier_cost"] + float(o["supplier_total_cost"]))
        sku_map[sku]["net_profit"] = round2(sku_map[sku]["net_profit"] + float(o["net_profit"]))
    top_skus = sorted(sku_map.values(), key=lambda x: x["net_profit"], reverse=True)[:8]

    return {
        "kpis": {
            "gross_revenue": gross_revenue,
            "supplier_spend": supplier_spend,
            "amazon_fees": amazon_fees,
            "overhead_buffers": overhead_buffers,
            "net_profit": net_profit,
            "avg_margin_pct": avg_margin_pct,
            "roi_pct": roi_pct,
            "total_orders": len(orders),
            "fulfilled_orders": len(fulfilled),
            "needs_review_orders": len(needs_review),
            "cancelled_orders": len(cancelled),
            "success_rate_pct": success_rate_pct,
            "active_listings": len(active_listings),
            "total_products": len(products),
            "morning_picks": sum(1 for p in products if p["morning_pick"]),
            "avg_spread_pct": avg_spread_pct,
        },
        "daily_series": daily_series,
        "by_retailer": by_retailer,
        "by_category": by_category,
        "top_skus": top_skus,
        "last_scan": dict(last_scan_row) if last_scan_row else None,
    }


def export_ledger_csv(db: Database) -> str:
    """Export all orders & P&L figures as RFC-4180 CSV."""
    with db.connect() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM orders ORDER BY id DESC").fetchall()]

    buf = io.StringIO()
    fields = [
        "order_number",
        "amazon_order_id",
        "created_at",
        "status",
        "sku",
        "product_name",
        "category",
        "quantity",
        "customer_name",
        "shipping_city",
        "shipping_province",
        "amazon_unit_price",
        "customer_total_paid",
        "supplier_retailer_name",
        "supplier_po_id",
        "supplier_total_cost",
        "amazon_fee",
        "overhead_buffer",
        "net_profit",
        "net_margin_pct",
        "carrier",
        "tracking_number",
        "payment_status",
    ]
    writer = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    return buf.getvalue()
