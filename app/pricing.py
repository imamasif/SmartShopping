"""Smart Pricing Engine: cross-retailer price analytics, fee modeling & suggested Amazon prices."""

from __future__ import annotations

import statistics
from typing import Any

from app.config import RETAILERS, get_referral_fee_pct


def round2(value: float) -> float:
    return round(float(value) + 1e-12, 2)


def compute_landed_cost(unit_price: float, shipping_fee: float) -> float:
    return round2(unit_price + shipping_fee)


def evaluate_margin(
    listing_price: float,
    supplier_landed_cost: float,
    category: str,
    settings: dict[str, Any],
    quantity: int = 1,
) -> dict[str, Any]:
    """Compute exact per-order financial breakdown for a given Amazon selling price."""
    referral_pct = get_referral_fee_pct(category)
    risk_pct = float(settings.get("return_risk_buffer_pct", 3.0))
    payment_pct = float(settings.get("payment_overhead_pct", 1.5))

    gross_revenue = round2(listing_price * quantity)
    total_supplier_cost = round2(supplier_landed_cost * quantity)
    amazon_fee = round2(gross_revenue * (referral_pct / 100.0))
    return_buffer = round2(gross_revenue * (risk_pct / 100.0))
    payment_overhead = round2(gross_revenue * (payment_pct / 100.0))
    total_fees = round2(amazon_fee + return_buffer + payment_overhead)

    net_profit = round2(gross_revenue - total_supplier_cost - total_fees)
    net_margin_pct = round2((net_profit / gross_revenue) * 100.0) if gross_revenue > 0 else 0.0
    roi_pct = round2((net_profit / total_supplier_cost) * 100.0) if total_supplier_cost > 0 else 0.0

    min_margin = float(settings.get("default_min_margin_pct", 12.0))
    if net_profit <= 0:
        viability = "LOSS"
    elif net_margin_pct < min_margin:
        viability = "LOW_MARGIN"
    elif net_margin_pct < float(settings.get("target_margin_pct", 22.0)):
        viability = "HEALTHY"
    else:
        viability = "STRONG"

    return {
        "listing_price": round2(listing_price),
        "quantity": quantity,
        "gross_revenue": gross_revenue,
        "supplier_landed_cost": total_supplier_cost,
        "referral_fee_pct": referral_pct,
        "amazon_fee": amazon_fee,
        "return_buffer": return_buffer,
        "payment_overhead": payment_overhead,
        "total_fees": total_fees,
        "net_profit": net_profit,
        "net_margin_pct": net_margin_pct,
        "roi_pct": roi_pct,
        "viability": viability,
    }


def _price_for_target_margin(
    supplier_landed_cost: float,
    category: str,
    settings: dict[str, Any],
    target_margin_pct: float,
) -> float:
    """Solve for listing price P such that (P - cost - fee_rate*P) / P = target_margin."""
    referral_pct = get_referral_fee_pct(category)
    risk_pct = float(settings.get("return_risk_buffer_pct", 3.0))
    payment_pct = float(settings.get("payment_overhead_pct", 1.5))
    total_pct_deductions = (referral_pct + risk_pct + payment_pct + target_margin_pct) / 100.0
    denominator = max(0.15, 1.0 - total_pct_deductions)
    raw = supplier_landed_cost / denominator
    # Psychological .99 rounding (or .49 for smaller items)
    return round2(max(supplier_landed_cost + 1.0, int(raw) + 0.99))


def analyze_product_pricing(
    quotes: list[dict[str, Any]],
    category: str,
    settings: dict[str, Any],
) -> dict[str, Any]:
    """Compare all retailer quotes for a product and produce pricing intelligence + 3 tiers."""
    enriched: list[dict[str, Any]] = []
    for q in quotes:
        retailer_meta = RETAILERS.get(q["retailer_id"], {})
        landed = compute_landed_cost(q["unit_price"], q["shipping_fee"])
        enriched.append(
            {
                **q,
                "retailer_name": retailer_meta.get("name", q["retailer_id"]),
                "retailer_short": retailer_meta.get("short", q["retailer_id"]),
                "retailer_color": retailer_meta.get("color", "#3b82f6"),
                "carrier": retailer_meta.get("carrier", "Canada Post"),
                "landed_cost": landed,
            }
        )

    enriched.sort(key=lambda item: (not bool(item["in_stock"]), item["landed_cost"]))
    in_stock = [q for q in enriched if q["in_stock"]]

    if not enriched:
        return {
            "quotes": [],
            "cheapest": None,
            "highest": None,
            "in_stock_count": 0,
            "retailer_count": 0,
            "min_price": 0.0,
            "max_price": 0.0,
            "avg_price": 0.0,
            "median_price": 0.0,
            "spread_cad": 0.0,
            "spread_pct": 0.0,
            "opportunity_score": 0,
            "suggestions": [],
        }

    pool = in_stock if in_stock else enriched
    landed_prices = [q["landed_cost"] for q in pool]
    cheapest = pool[0]
    highest = max(pool, key=lambda x: x["landed_cost"])

    min_p = round2(min(landed_prices))
    max_p = round2(max(landed_prices))
    avg_p = round2(statistics.mean(landed_prices))
    med_p = round2(statistics.median(landed_prices))
    spread_cad = round2(max_p - min_p)
    spread_pct = round2((spread_cad / min_p) * 100.0) if min_p > 0 else 0.0

    # Mark delta from cheapest on each quote
    for q in enriched:
        q["delta_from_cheapest"] = round2(q["landed_cost"] - min_p)
        q["is_cheapest"] = bool(q["in_stock"] and q["id"] == cheapest["id"])

    # Build 3 Smart Pricing Suggestions
    min_margin = float(settings.get("default_min_margin_pct", 12.0))
    target_margin = float(settings.get("target_margin_pct", 22.0))

    comp_floor = _price_for_target_margin(min_p, category, settings, max(min_margin, 14.0))
    comp_price = round2(min(max(comp_floor, round2(avg_p * 0.96)), round2(max_p * 1.05)))
    if comp_price < comp_floor:
        comp_price = comp_floor

    rec_floor = _price_for_target_margin(min_p, category, settings, target_margin)
    rec_anchor = round2(max(rec_floor, min(max_p, round2((avg_p + max_p) / 2.0))))
    # Snap neatly to .99
    rec_price = round2(int(rec_anchor) + 0.99)
    if rec_price < rec_floor:
        rec_price = rec_floor

    prem_floor = _price_for_target_margin(min_p, category, settings, max(target_margin + 9.0, 30.0))
    prem_price = round2(max(prem_floor, int(max_p * 1.08) + 0.99))

    tiers_raw = [
        (
            "competitive",
            "Fast-Sell Competitive",
            comp_price,
            "Undercuts upper competitor prices for higher Amazon Buy Box velocity while protecting your floor margin.",
        ),
        (
            "recommended",
            "Recommended Optimal",
            rec_price,
            "Best balance of market competitiveness and healthy net cut after Amazon referral fees & risk reserve.",
        ),
        (
            "premium",
            "Premium Margin",
            prem_price,
            "Maximizes profit per order when competitors run low on stock or you target convenience buyers.",
        ),
    ]

    suggestions: list[dict[str, Any]] = []
    for key, label, price, rationale in tiers_raw:
        metrics = evaluate_margin(price, min_p, category, settings)
        suggestions.append(
            {
                "tier": key,
                "label": label,
                "rationale": rationale,
                **metrics,
            }
        )

    # Opportunity Score (0–100): blends spread %, achievable recommended net margin, and supplier redundancy
    rec_margin = suggestions[1]["net_margin_pct"]
    redundancy_bonus = min(20.0, len(in_stock) * 4.0)
    spread_component = min(45.0, spread_pct * 1.35)
    margin_component = min(35.0, max(0.0, rec_margin * 1.25))
    opportunity_score = int(round(min(99.0, redundancy_bonus + spread_component + margin_component)))

    return {
        "quotes": enriched,
        "cheapest": cheapest,
        "highest": highest,
        "in_stock_count": len(in_stock),
        "retailer_count": len(enriched),
        "min_price": min_p,
        "max_price": max_p,
        "avg_price": avg_p,
        "median_price": med_p,
        "spread_cad": spread_cad,
        "spread_pct": spread_pct,
        "opportunity_score": opportunity_score,
        "suggestions": suggestions,
    }
