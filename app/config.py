"""Application configuration, retailer registry, category fees, return windows, tax rates & guardrails."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DEFAULT_DB_PATH = Path(os.getenv("SMARTSHOPPING_DB_PATH", str(DATA_DIR / "smartshopping.db")))

APP_VERSION = "2.0.0"

RETAILERS: dict[str, dict[str, Any]] = {
    "home_depot": {
        "id": "home_depot",
        "name": "Home Depot Canada",
        "short": "Home Depot",
        "color": "#f96302",
        "domain": "homedepot.ca",
        "free_shipping_threshold": 45.0,
        "default_shipping": 7.99,
        "avg_delivery_days": 3,
        "carrier": "Purolator",
        "return_window_days": 90,
        "category_return_days": {"Electronics & Appliances": 30},
    },
    "canadian_tire": {
        "id": "canadian_tire",
        "name": "Canadian Tire",
        "short": "Canadian Tire",
        "color": "#d91e2a",
        "domain": "canadiantire.ca",
        "free_shipping_threshold": 50.0,
        "default_shipping": 8.99,
        "avg_delivery_days": 3,
        "carrier": "Canada Post",
        "return_window_days": 90,
        "category_return_days": {"Electronics & Appliances": 30},
    },
    "shoppers_drug_mart": {
        "id": "shoppers_drug_mart",
        "name": "Shoppers Drug Mart",
        "short": "Shoppers",
        "color": "#e31837",
        "domain": "shoppersdrugmart.ca",
        "free_shipping_threshold": 50.0,
        "default_shipping": 6.99,
        "avg_delivery_days": 2,
        "carrier": "Canada Post",
        "return_window_days": 30,
        "category_return_days": {"Groceries & Pantry": 14},
    },
    "superstore": {
        "id": "superstore",
        "name": "Real Canadian Superstore",
        "short": "Superstore",
        "color": "#16a34a",
        "domain": "realcanadiansuperstore.ca",
        "free_shipping_threshold": 60.0,
        "default_shipping": 4.95,
        "avg_delivery_days": 2,
        "carrier": "PC Express / Purolator",
        "return_window_days": 30,
        "category_return_days": {"Groceries & Pantry": 14},
    },
    "walmart_ca": {
        "id": "walmart_ca",
        "name": "Walmart Canada",
        "short": "Walmart CA",
        "color": "#0071ce",
        "domain": "walmart.ca",
        "free_shipping_threshold": 35.0,
        "default_shipping": 5.97,
        "avg_delivery_days": 2,
        "carrier": "FedEx Canada",
        "return_window_days": 90,
        "category_return_days": {"Electronics & Appliances": 30, "Groceries & Pantry": 30},
    },
    "costco_ca": {
        "id": "costco_ca",
        "name": "Costco Canada",
        "short": "Costco CA",
        "color": "#0284c7",
        "domain": "costco.ca",
        "free_shipping_threshold": 75.0,
        "default_shipping": 4.99,
        "avg_delivery_days": 3,
        "carrier": "UPS Canada",
        "return_window_days": 90,
        "category_return_days": {"Electronics & Appliances": 90},
    },
    "staples_ca": {
        "id": "staples_ca",
        "name": "Staples Canada",
        "short": "Staples CA",
        "color": "#dc2626",
        "domain": "staples.ca",
        "free_shipping_threshold": 35.0,
        "default_shipping": 6.95,
        "avg_delivery_days": 2,
        "carrier": "Purolator",
        "return_window_days": 30,
        "category_return_days": {"Electronics & Appliances": 14},
    },
}

CATEGORY_REFERRAL_FEES: dict[str, float] = {
    "Baby & Diapers": 12.0,
    "Groceries & Pantry": 8.0,
    "Household & Daily Usage": 15.0,
    "Tools & Home Improvement": 15.0,
    "Health & Beauty": 12.0,
    "Apparel & Clothing": 17.0,
    "Electronics & Appliances": 8.0,
}

PROVINCE_TAX_RATES: dict[str, float] = {
    "ON": 0.13,
    "BC": 0.12,
    "AB": 0.05,
    "QC": 0.14975,
    "NS": 0.15,
    "NB": 0.15,
    "NL": 0.15,
    "PE": 0.15,
    "MB": 0.12,
    "SK": 0.11,
}

FEATURED_SECTIONS: list[str] = [
    "Featured Deals",
    "Daily Essentials",
    "Home & Tools Spotlight",
    "Baby & Family",
    "Trending Now",
]

DEFAULT_SETTINGS: dict[str, Any] = {
    "mode": os.getenv("SMARTSHOPPING_MODE", "mock"),
    "amazon_store_name": os.getenv("AMAZON_STORE_NAME", "SmartShopping Canada Store"),
    "amazon_marketplace": "Amazon.ca (A2EUQ1WTGCTBG2)",
    "amazon_seller_id": os.getenv("AMAZON_SELLER_ID", "MOCK-SELLER-CA-90421"),
    "currency": "CAD",
    "default_min_margin_pct": 12.0,
    "target_margin_pct": 22.0,
    "return_risk_buffer_pct": 3.0,
    "payment_overhead_pct": 1.5,
    "auto_fulfill_enabled": True,
    "auto_failover_enabled": True,
    "max_price_drift_pct": 6.0,
    # Smart Return Window Margin Policy (Customer Window = min(cap, Source Window - Buffer))
    "return_buffer_days": 8,
    "max_customer_return_days": 30,
    "min_customer_return_days": 7,
    "storefront_free_shipping_threshold": 50.0,
    "storefront_flat_shipping": 6.99,
}


def get_referral_fee_pct(category: str) -> float:
    return CATEGORY_REFERRAL_FEES.get(category, 15.0)


def get_tax_rate(province: str) -> float:
    return PROVINCE_TAX_RATES.get(province.upper().strip(), 0.13)
