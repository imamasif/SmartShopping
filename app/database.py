"""SQLite persistence layer, schema initialization, and realistic Canadian retail seed data."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from app.config import DEFAULT_DB_PATH, DEFAULT_SETTINGS


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class Database:
    """Thread-safe lightweight SQLite wrapper for SmartShopping."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        self.db_path = Path(db_path) if db_path else DEFAULT_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()
        self.ensure_defaults_and_seed()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS products (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    sku TEXT UNIQUE NOT NULL,
                    name TEXT NOT NULL,
                    brand TEXT NOT NULL,
                    category TEXT NOT NULL,
                    upc TEXT DEFAULT '',
                    description TEXT DEFAULT '',
                    morning_pick INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS retailer_quotes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    product_id INTEGER NOT NULL,
                    retailer_id TEXT NOT NULL,
                    unit_price REAL NOT NULL,
                    shipping_fee REAL NOT NULL DEFAULT 0.0,
                    in_stock INTEGER NOT NULL DEFAULT 1,
                    delivery_days INTEGER NOT NULL DEFAULT 3,
                    product_url TEXT DEFAULT '',
                    last_checked_at TEXT NOT NULL,
                    UNIQUE(product_id, retailer_id),
                    FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS price_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    product_id INTEGER NOT NULL,
                    retailer_id TEXT NOT NULL,
                    landed_cost REAL NOT NULL,
                    recorded_at TEXT NOT NULL,
                    FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS amazon_listings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    product_id INTEGER UNIQUE NOT NULL,
                    asin TEXT UNIQUE NOT NULL,
                    amazon_price REAL NOT NULL,
                    max_supplier_cost REAL NOT NULL,
                    min_margin_pct REAL NOT NULL,
                    auto_fulfill INTEGER NOT NULL DEFAULT 1,
                    status TEXT NOT NULL DEFAULT 'ACTIVE',
                    notes TEXT DEFAULT '',
                    listed_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (product_id) REFERENCES products(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS orders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    order_number TEXT UNIQUE NOT NULL,
                    amazon_order_id TEXT UNIQUE NOT NULL,
                    listing_id INTEGER NOT NULL,
                    product_id INTEGER NOT NULL,
                    product_name TEXT NOT NULL,
                    sku TEXT NOT NULL,
                    category TEXT NOT NULL,
                    quantity INTEGER NOT NULL DEFAULT 1,
                    customer_name TEXT NOT NULL,
                    customer_email TEXT NOT NULL,
                    shipping_street TEXT NOT NULL,
                    shipping_city TEXT NOT NULL,
                    shipping_province TEXT NOT NULL,
                    shipping_postal_code TEXT NOT NULL,
                    payment_method_label TEXT NOT NULL,
                    payment_auth_id TEXT DEFAULT '',
                    payment_status TEXT NOT NULL DEFAULT 'AUTHORIZED',
                    amazon_unit_price REAL NOT NULL,
                    customer_total_paid REAL NOT NULL,
                    supplier_retailer_id TEXT DEFAULT '',
                    supplier_retailer_name TEXT DEFAULT '',
                    supplier_po_id TEXT DEFAULT '',
                    supplier_unit_cost REAL NOT NULL DEFAULT 0.0,
                    supplier_total_cost REAL NOT NULL DEFAULT 0.0,
                    amazon_fee REAL NOT NULL DEFAULT 0.0,
                    overhead_buffer REAL NOT NULL DEFAULT 0.0,
                    net_profit REAL NOT NULL DEFAULT 0.0,
                    net_margin_pct REAL NOT NULL DEFAULT 0.0,
                    carrier TEXT DEFAULT '',
                    tracking_number TEXT DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'ORDER_RECEIVED',
                    customer_notified INTEGER NOT NULL DEFAULT 0,
                    failure_reason TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (listing_id) REFERENCES amazon_listings(id),
                    FOREIGN KEY (product_id) REFERENCES products(id)
                );

                CREATE TABLE IF NOT EXISTS order_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    order_id INTEGER NOT NULL,
                    stage TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'OK',
                    message TEXT NOT NULL,
                    metadata_json TEXT DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (order_id) REFERENCES orders(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS scan_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    products_scanned INTEGER NOT NULL,
                    quotes_updated INTEGER NOT NULL,
                    price_drops_found INTEGER NOT NULL,
                    summary TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    def get_settings(self) -> dict[str, Any]:
        result = dict(DEFAULT_SETTINGS)
        with self.connect() as conn:
            rows = conn.execute("SELECT key, value_json FROM settings").fetchall()
            for r in rows:
                try:
                    result[r["key"]] = json.loads(r["value_json"])
                except json.JSONDecodeError:
                    result[r["key"]] = r["value_json"]
        return result

    def update_settings(self, updates: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self.connect() as conn:
            for k, v in updates.items():
                if v is None:
                    continue
                conn.execute(
                    """
                    INSERT INTO settings (key, value_json, updated_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
                    """,
                    (k, json.dumps(v), now),
                )
        return self.get_settings()

    def ensure_defaults_and_seed(self) -> None:
        now = utc_now_iso()
        with self.connect() as conn:
            existing_settings = conn.execute("SELECT COUNT(*) AS c FROM settings").fetchone()["c"]
            if existing_settings == 0:
                for k, v in DEFAULT_SETTINGS.items():
                    conn.execute(
                        "INSERT INTO settings (key, value_json, updated_at) VALUES (?, ?, ?)",
                        (k, json.dumps(v), now),
                    )

            existing_products = conn.execute("SELECT COUNT(*) AS c FROM products").fetchone()["c"]
            if existing_products == 0:
                self._seed_initial_catalog(conn)

    def _seed_initial_catalog(self, conn: sqlite3.Connection) -> None:
        """Populate realistic Canadian multi-retailer products, listings, and historical orders."""
        now_dt = datetime.now(timezone.utc).replace(microsecond=0)
        now = now_dt.isoformat()

        catalog = [
            {
                "sku": "SS-PAM-SW4-150",
                "name": "Pampers Swaddlers Diapers Size 4, Super Economy Pack (150 ct)",
                "brand": "Pampers",
                "category": "Baby & Diapers",
                "upc": "037000765127",
                "description": "Ultra-soft breathable baby diapers with Blowout Barrier & Wetness Indicator.",
                "morning_pick": 1,
                "quotes": [
                    ("superstore", 42.99, 0.00, 1, 2),
                    ("walmart_ca", 44.97, 0.00, 1, 2),
                    ("costco_ca", 46.99, 0.00, 1, 3),
                    ("shoppers_drug_mart", 56.99, 0.00, 1, 2),
                ],
                "listing": ("B0SS001PAM", 62.99, 48.00, 12.0),
            },
            {
                "sku": "SS-PAM-WIP-720",
                "name": "Pampers Sensitive Baby Wipes Fragrance-Free (10 Pop-Top Packs, 720 ct)",
                "brand": "Pampers",
                "category": "Baby & Diapers",
                "upc": "037000843214",
                "description": "Hypoallergenic, clinically proven gentle wipes for sensitive newborn skin.",
                "morning_pick": 1,
                "quotes": [
                    ("walmart_ca", 23.47, 0.00, 1, 2),
                    ("superstore", 25.99, 0.00, 1, 2),
                    ("costco_ca", 26.49, 0.00, 1, 3),
                    ("shoppers_drug_mart", 33.99, 0.00, 1, 2),
                ],
                "listing": ("B0SS002WIP", 36.99, 27.50, 12.0),
            },
            {
                "sku": "SS-DEW-20V-DRL",
                "name": "DEWALT 20V MAX Cordless Drill/Driver Kit with 2 Batteries & Charger",
                "brand": "DEWALT",
                "category": "Tools & Home Improvement",
                "upc": "885911321891",
                "description": "Compact 1/2-inch high-torque brushless drill kit with carrying bag.",
                "morning_pick": 1,
                "quotes": [
                    ("home_depot", 139.00, 0.00, 1, 2),
                    ("canadian_tire", 169.99, 0.00, 1, 3),
                    ("walmart_ca", 174.98, 0.00, 1, 3),
                    ("costco_ca", 159.99, 0.00, 0, 4),
                ],
                "listing": ("B0SS003DEW", 209.99, 155.00, 14.0),
            },
            {
                "sku": "SS-TID-POD-112",
                "name": "Tide PODS 3-in-1 Laundry Detergent Pacs Spring Meadow (112 ct)",
                "brand": "Tide",
                "category": "Household & Daily Usage",
                "upc": "037000930440",
                "description": "Concentrated HE turbo detergent, stain remover, and color protector.",
                "morning_pick": 1,
                "quotes": [
                    ("costco_ca", 28.99, 0.00, 1, 3),
                    ("walmart_ca", 31.97, 0.00, 1, 2),
                    ("superstore", 34.99, 0.00, 1, 2),
                    ("canadian_tire", 38.99, 0.00, 1, 3),
                    ("shoppers_drug_mart", 41.99, 0.00, 1, 2),
                ],
                "listing": ("B0SS004TID", 44.99, 34.00, 14.0),
            },
            {
                "sku": "SS-LAV-ESP-1KG",
                "name": "Lavazza Super Crema Whole Bean Espresso Coffee Blend (1 kg)",
                "brand": "Lavazza",
                "category": "Groceries & Pantry",
                "upc": "041953060711",
                "description": "Medium roast Italian espresso blend with honey, almond, and dried fruit notes.",
                "morning_pick": 1,
                "quotes": [
                    ("superstore", 21.99, 0.00, 1, 2),
                    ("costco_ca", 22.99, 0.00, 1, 3),
                    ("walmart_ca", 26.47, 0.00, 1, 2),
                    ("shoppers_drug_mart", 31.49, 0.00, 1, 2),
                ],
                "listing": ("B0SS005LAV", 32.99, 25.00, 12.0),
            },
            {
                "sku": "SS-CER-CLN-473",
                "name": "CeraVe Foaming Facial Cleanser for Normal to Oily Skin (473 mL, 2-Pack)",
                "brand": "CeraVe",
                "category": "Health & Beauty",
                "upc": "3606000537439",
                "description": "Dermatologist-developed gel cleanser with 3 essential ceramides & niacinamide.",
                "morning_pick": 1,
                "quotes": [
                    ("walmart_ca", 31.94, 0.00, 1, 2),
                    ("superstore", 34.98, 0.00, 1, 2),
                    ("shoppers_drug_mart", 43.98, 0.00, 1, 2),
                    ("costco_ca", 33.49, 0.00, 1, 3),
                ],
                "listing": ("B0SS006CER", 47.99, 36.00, 14.0),
            },
            {
                "sku": "SS-NIN-AIR-5QT",
                "name": "Ninja Air Fryer Pro 4-in-1, 5-Quart Nonstick Basket (Air Fry, Roast, Reheat)",
                "brand": "Ninja",
                "category": "Electronics & Appliances",
                "upc": "622356588454",
                "description": "Up to 400°F crisp technology with dishwasher-safe ceramic basket.",
                "morning_pick": 1,
                "quotes": [
                    ("canadian_tire", 99.99, 0.00, 1, 3),
                    ("walmart_ca", 109.98, 0.00, 1, 2),
                    ("home_depot", 124.00, 0.00, 1, 3),
                    ("costco_ca", 114.99, 0.00, 1, 3),
                ],
                "listing": ("B0SS007NIN", 139.99, 112.00, 12.0),
            },
            {
                "sku": "SS-LEV-511-JNS",
                "name": "Levi's Men's 511 Slim Fit Stretch Denim Jeans (Dark Indigo)",
                "brand": "Levi's",
                "category": "Apparel & Clothing",
                "upc": "052177901234",
                "description": "Classic slim-fit comfort stretch denim built for everyday durability.",
                "morning_pick": 0,
                "quotes": [
                    ("costco_ca", 44.99, 0.00, 1, 3),
                    ("walmart_ca", 54.98, 0.00, 1, 2),
                    ("canadian_tire", 69.99, 0.00, 1, 3),
                ],
                "listing": None,
            },
            {
                "sku": "SS-DYK-LED-BULB",
                "name": "Philips Hue White & Color Ambiance A19 Smart LED Starter Kit (4-Pack)",
                "brand": "Philips Hue",
                "category": "Tools & Home Improvement",
                "upc": "046677562786",
                "description": "16 million colors, voice control compatible with Alexa & Google Home.",
                "morning_pick": 1,
                "quotes": [
                    ("home_depot", 149.00, 0.00, 1, 2),
                    ("staples_ca", 164.99, 0.00, 1, 2),
                    ("canadian_tire", 179.99, 0.00, 1, 3),
                    ("walmart_ca", 184.98, 0.00, 1, 2),
                ],
                "listing": None,
            },
            {
                "sku": "SS-BMT-TRL-24PK",
                "name": "Bounty Select-A-Size Paper Towels, 12 Triple Rolls (= 36 Regular Rolls)",
                "brand": "Bounty",
                "category": "Household & Daily Usage",
                "upc": "037000744153",
                "description": "2X more absorbent quilted paper towels with customizable sheet size.",
                "morning_pick": 1,
                "quotes": [
                    ("costco_ca", 26.99, 0.00, 1, 3),
                    ("superstore", 29.49, 0.00, 1, 2),
                    ("walmart_ca", 31.97, 0.00, 1, 2),
                    ("home_depot", 34.98, 0.00, 1, 3),
                    ("shoppers_drug_mart", 37.99, 0.00, 1, 2),
                ],
                "listing": None,
            },
            {
                "sku": "SS-NTR-OLV-2L",
                "name": "Terra Delyssa Organic Extra Virgin Olive Oil Cold Pressed (2 x 1L)",
                "brand": "Terra Delyssa",
                "category": "Groceries & Pantry",
                "upc": "6191509901284",
                "description": "Single-origin USDA & Canada Organic cold-pressed olive oil.",
                "morning_pick": 0,
                "quotes": [
                    ("costco_ca", 27.99, 0.00, 1, 3),
                    ("superstore", 31.98, 0.00, 1, 2),
                    ("walmart_ca", 34.47, 0.00, 1, 2),
                    ("shoppers_drug_mart", 39.98, 0.00, 1, 2),
                ],
                "listing": None,
            },
            {
                "sku": "SS-CHP-HDY-FLC",
                "name": "Champion Powerblend Fleece Pullover Hoodie (Charcoal Heather, L)",
                "brand": "Champion",
                "category": "Apparel & Clothing",
                "upc": "194959112098",
                "description": "Midweight cotton-poly fleece hoodie resistant to shrinking and pilling.",
                "morning_pick": 0,
                "quotes": [
                    ("costco_ca", 29.99, 0.00, 1, 3),
                    ("walmart_ca", 39.97, 0.00, 1, 2),
                    ("canadian_tire", 49.99, 0.00, 1, 3),
                ],
                "listing": None,
            },
        ]

        product_ids: dict[str, int] = {}
        listing_ids: dict[str, int] = {}

        for item in catalog:
            cur = conn.execute(
                """
                INSERT INTO products (sku, name, brand, category, upc, description, morning_pick, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item["sku"],
                    item["name"],
                    item["brand"],
                    item["category"],
                    item["upc"],
                    item["description"],
                    item["morning_pick"],
                    now,
                    now,
                ),
            )
            pid = int(cur.lastrowid)
            product_ids[item["sku"]] = pid

            for retailer_id, unit_price, ship_fee, in_stock, days in item["quotes"]:
                url = f"https://www.{retailer_id.replace('_', '')}.ca/product/{item['sku'].lower()}"
                conn.execute(
                    """
                    INSERT INTO retailer_quotes
                        (product_id, retailer_id, unit_price, shipping_fee, in_stock, delivery_days, product_url, last_checked_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (pid, retailer_id, unit_price, ship_fee, in_stock, days, url, now),
                )
                # Seed 5-day price history points for chart richness
                for d_back in (5, 3, 1, 0):
                    hist_dt = (now_dt - timedelta(days=d_back)).isoformat()
                    drift = (d_back % 3 - 1) * 0.75
                    conn.execute(
                        """
                        INSERT INTO price_history (product_id, retailer_id, landed_cost, recorded_at)
                        VALUES (?, ?, ?, ?)
                        """,
                        (pid, retailer_id, round(max(1.0, unit_price + ship_fee + drift), 2), hist_dt),
                    )

            if item["listing"]:
                asin, amz_price, max_cost, min_m = item["listing"]
                lcur = conn.execute(
                    """
                    INSERT INTO amazon_listings
                        (product_id, asin, amazon_price, max_supplier_cost, min_margin_pct, auto_fulfill, status, notes, listed_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, 1, 'ACTIVE', 'Morning curated Amazon listing', ?, ?)
                    """,
                    (pid, asin, amz_price, max_cost, min_m, now, now),
                )
                listing_ids[item["sku"]] = int(lcur.lastrowid)

        # Seed 6 realistic historical orders across the last 5 days so dashboard KPIs & traces work out-of-the-box
        sample_orders = [
            (
                "SS-ORD-1001",
                "702-4819203-1140211",
                "SS-PAM-SW4-150",
                "Pampers Swaddlers Diapers Size 4, Super Economy Pack (150 ct)",
                "Baby & Diapers",
                2,
                "Priya Nair",
                "priya.nair@example.ca",
                "412 Lakeshore Blvd W",
                "Toronto",
                "ON",
                "M5V 1B8",
                "Visa •••• 4242",
                62.99,
                "superstore",
                "Real Canadian Superstore",
                "SUP-PO-88101",
                42.99,
                "PC Express / Purolator",
                "PUR992104881CA",
                "DELIVERED",
                4,
            ),
            (
                "SS-ORD-1002",
                "702-9103847-5521094",
                "SS-DEW-20V-DRL",
                "DEWALT 20V MAX Cordless Drill/Driver Kit with 2 Batteries & Charger",
                "Tools & Home Improvement",
                1,
                "Marcus Tremblay",
                "m.tremblay@example.ca",
                "88 Rue Sainte-Catherine",
                "Montreal",
                "QC",
                "H2X 1Z4",
                "Mastercard •••• 8819",
                209.99,
                "home_depot",
                "Home Depot Canada",
                "HD-PO-77412",
                139.00,
                "Purolator",
                "PUR881203941CA",
                "DELIVERED",
                3,
            ),
            (
                "SS-ORD-1003",
                "702-3328190-6674209",
                "SS-TID-POD-112",
                "Tide PODS 3-in-1 Laundry Detergent Pacs Spring Meadow (112 ct)",
                "Household & Daily Usage",
                2,
                "Hannah Brooks",
                "hannah.brooks@example.ca",
                "1290 Jasper Ave",
                "Edmonton",
                "AB",
                "T5K 0M4",
                "Visa •••• 1031",
                44.99,
                "costco_ca",
                "Costco Canada",
                "CST-PO-50922",
                28.99,
                "UPS Canada",
                "1Z999AA10123456784",
                "IN_TRANSIT",
                2,
            ),
            (
                "SS-ORD-1004",
                "702-7741029-9981234",
                "SS-NIN-AIR-5QT",
                "Ninja Air Fryer Pro 4-in-1, 5-Quart Nonstick Basket (Air Fry, Roast, Reheat)",
                "Electronics & Appliances",
                1,
                "Daniel Chen",
                "daniel.chen@example.ca",
                "2245 West Broadway",
                "Vancouver",
                "BC",
                "V6K 2E4",
                "Amex •••• 3001",
                139.99,
                "canadian_tire",
                "Canadian Tire",
                "CT-PO-61209",
                99.99,
                "Canada Post",
                "CP440192837CA",
                "OUT_FOR_DELIVERY",
                1,
            ),
            (
                "SS-ORD-1005",
                "702-6620194-4418273",
                "SS-CER-CLN-473",
                "CeraVe Foaming Facial Cleanser for Normal to Oily Skin (473 mL, 2-Pack)",
                "Health & Beauty",
                1,
                "Aisha Rahman",
                "aisha.rahman@example.ca",
                "650 Hurontario St",
                "Mississauga",
                "ON",
                "L5G 3J2",
                "Visa •••• 9012",
                47.99,
                "walmart_ca",
                "Walmart Canada",
                "WMT-PO-33918",
                31.94,
                "FedEx Canada",
                "FDX773910284CA",
                "CUSTOMER_CONFIRMED",
                0,
            ),
            (
                "SS-ORD-1006",
                "702-5519082-2201938",
                "SS-LAV-ESP-1KG",
                "Lavazza Super Crema Whole Bean Espresso Coffee Blend (1 kg)",
                "Groceries & Pantry",
                3,
                "Liam O'Connor",
                "liam.oconnor@example.ca",
                "310 Bank St",
                "Ottawa",
                "ON",
                "K2P 1X8",
                "Mastercard •••• 5510",
                32.99,
                "superstore",
                "Real Canadian Superstore",
                "SUP-PO-88490",
                21.99,
                "PC Express / Purolator",
                "PUR551902841CA",
                "DELIVERED",
                1,
            ),
        ]

        fee_map = {
            "Baby & Diapers": 12.0,
            "Tools & Home Improvement": 15.0,
            "Household & Daily Usage": 15.0,
            "Electronics & Appliances": 8.0,
            "Health & Beauty": 12.0,
            "Groceries & Pantry": 8.0,
        }

        for row in sample_orders:
            (
                ord_num,
                amz_oid,
                sku,
                pname,
                cat,
                qty,
                cname,
                cemail,
                street,
                city,
                prov,
                postal,
                pay_lbl,
                amz_unit,
                sup_id,
                sup_name,
                sup_po,
                sup_unit,
                carrier,
                tracking,
                status,
                days_ago,
            ) = row

            created = (now_dt - timedelta(days=days_ago, hours=3)).isoformat()
            updated = (now_dt - timedelta(days=max(0, days_ago - 1))).isoformat()
            gross = round(amz_unit * qty, 2)
            sup_total = round(sup_unit * qty, 2)
            amz_fee = round(gross * (fee_map.get(cat, 15.0) / 100.0), 2)
            overhead = round(gross * 0.045, 2)
            net_profit = round(gross - sup_total - amz_fee - overhead, 2)
            net_margin = round((net_profit / gross) * 100.0, 2)

            ocur = conn.execute(
                """
                INSERT INTO orders (
                    order_number, amazon_order_id, listing_id, product_id, product_name, sku, category,
                    quantity, customer_name, customer_email, shipping_street, shipping_city,
                    shipping_province, shipping_postal_code, payment_method_label, payment_auth_id,
                    payment_status, amazon_unit_price, customer_total_paid, supplier_retailer_id,
                    supplier_retailer_name, supplier_po_id, supplier_unit_cost, supplier_total_cost,
                    amazon_fee, overhead_buffer, net_profit, net_margin_pct, carrier, tracking_number,
                    status, customer_notified, failure_reason, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'CAPTURED', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, '', ?, ?)
                """,
                (
                    ord_num,
                    amz_oid,
                    listing_ids[sku],
                    product_ids[sku],
                    pname,
                    sku,
                    cat,
                    qty,
                    cname,
                    cemail,
                    street,
                    city,
                    prov,
                    postal,
                    pay_lbl,
                    f"AUTH-{ord_num[-4:]}",
                    amz_unit,
                    gross,
                    sup_id,
                    sup_name,
                    sup_po,
                    sup_unit,
                    sup_total,
                    amz_fee,
                    overhead,
                    net_profit,
                    net_margin,
                    carrier,
                    tracking,
                    status,
                    created,
                    updated,
                ),
            )
            oid = int(ocur.lastrowid)

            # Audit timeline events
            stages = [
                ("ORDER_RECEIVED", "AmazonStoreConnector", f"Received Amazon order {amz_oid} from {cname} (${gross:.2f} authorized on {pay_lbl})."),
                ("SUPPLIER_RECHECK", "PriceIntelligenceAgent", f"Verified live stock & lowest landed cost at {sup_name} (${sup_unit:.2f}/unit). Margin {net_margin:.1f}% passes guardrail."),
                ("SUPPLIER_ORDER_PLACED", "FulfillmentAgent", f"Placed purchase order {sup_po} with {sup_name} for ${sup_total:.2f} shipping directly to {city}, {prov}."),
                ("CUSTOMER_CONFIRMED", "AmazonStoreConnector", f"Captured ${gross:.2f} from customer, recorded ${net_profit:.2f} net profit, and emailed order confirmation."),
            ]
            if status in ("IN_TRANSIT", "OUT_FOR_DELIVERY", "DELIVERED"):
                stages.append(("IN_TRANSIT", "CarrierTracker", f"Package scanned by {carrier} (Tracking: {tracking}). Uploaded tracking to Amazon."))
            if status in ("OUT_FOR_DELIVERY", "DELIVERED"):
                stages.append(("OUT_FOR_DELIVERY", "CarrierTracker", f"Out for delivery in {city}, {prov} via {carrier}."))
            if status == "DELIVERED":
                stages.append(("DELIVERED", "CarrierTracker", f"Delivered to {street}, {city}, {prov}. Order cycle complete."))

            for idx, (stg, actor, msg) in enumerate(stages):
                ev_dt = (now_dt - timedelta(days=days_ago, hours=3) + timedelta(minutes=idx * 25)).isoformat()
                conn.execute(
                    """
                    INSERT INTO order_events (order_id, stage, actor, status, message, metadata_json, created_at)
                    VALUES (?, ?, ?, 'OK', ?, '{}', ?)
                    """,
                    (oid, stg, actor, msg, ev_dt),
                )

        conn.execute(
            """
            INSERT INTO scan_runs (products_scanned, quotes_updated, price_drops_found, summary, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (len(catalog), 46, 5, "Initial morning multi-retailer catalog scan completed across 7 Canadian stores.", now),
        )
