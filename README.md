# SmartShopping — Multi-Retailer Price Intelligence & Automated Amazon Fulfillment Portal

A modern Python web application (**FastAPI + SQLite + Interactive Multi-Theme Dashboard**) designed for zero-inventory retail arbitrage and end-to-end order fulfillment tracking across Canadian retailers (**Home Depot Canada, Canadian Tire, Shoppers Drug Mart, Real Canadian Superstore, Walmart Canada, Costco Canada, and Staples Canada**) and your **Amazon.ca Store**.

---

## Key Capabilities (v2.0.0)

1. **🛍️ Customer E-Commerce Storefront (`/shop` — Mantine-Inspired UI)**
   - Complete customer-facing online shopping website powered by Python/FastAPI with Mantine-inspired cards, steppers, drawers, modals, keyboard accessibility, and **☀️ White / 🌙 Night / ⚫ Black** themes.
   - Displays **real source product photos, multi-image galleries & product videos** configured from Admin (including an automatic OpenGraph source-page media extractor).
   - **Categories, Featured Sections, Instant Search, Sorting, Persistent Shopping Cart (`+` / `-` steppers & free-shipping progress bar), 4-Step Payment Checkout Wizard** (with Canadian provincial tax calculation & `SMART5` promo code), **Wishlist (❤️)**, and **Price-Threshold Drop Alerts (🔔)** that notify shoppers when a watched item reaches their target price.
   - **Admin Show / Hide Visibility Control:** Hide or show any item on `/shop` in 1 click directly from the Admin Portal.

2. **↩️ Smart Return Policy Margin Engine & RMA Desk**
   - Automatically calculates each product's customer return window by subtracting your configurable safety buffer from the original retailer's return policy (`Customer Return Window = min(Cap, Source Retailer Window − Buffer Days)` — e.g., 30-day retailer window − 8-day buffer = **22-Day Easy Customer Return**, guaranteeing 8 days to receive the item back and return it to the source store).
   - Shoppers can initiate easy returns with instant prepaid return labels from `/shop` → *Orders & Returns*; Admin manages the full RMA workflow (`REQUESTED` → `APPROVED_LABEL_SENT` → `RECEIVED_FROM_CUSTOMER` → `RETURNED_TO_SOURCE` → `REFUNDED_CLOSED`).

3. **🌅 Morning Sourcing & Competitor Price Comparison (`/`)**
   - Browse, search, and curate your daily Morning Picks across **Baby & Diapers (e.g., Pampers)**, **Groceries & Pantry**, **Household & Daily Usage**, **Tools & Home Improvement**, **Health & Beauty**, **Apparel & Clothing**, and **Electronics & Appliances**.
   - Run **Morning Price Scans** across all 7 Canadian retailers, compare landed costs (`unit price + shipping`), inspect **Min Price, Max Price, Spread ($ / %)**, and **Opportunity Score (0–100)**.
   - Add new SKUs or update any retailer quote anytime.

2. **🧠 Smart Amazon Pricing Advisor & Storefront Control**
   - Automatically calculates **Amazon Referral Fees** (by category), **Return/Risk Buffer**, and **Payment Processing Overhead**.
   - Recommends **3 Pricing Tiers** (*Fast-Sell Competitive*, *Recommended Optimal*, *Premium Margin*) and includes a **live custom price P&L calculator** showing your exact **Net Cut ($), Net Margin (%), and ROI (%)**.
   - Full control over your Amazon listings: publish, re-price, pause/resume, set **Max Supplier Cost ceilings**, and **Min Margin floors**.

3. **🚚 Automated Zero-Inventory Fulfillment Pipeline & Failover**
   - No inventory is pre-purchased. When a customer places an order on your Amazon Store:
     1. **`ORDER_RECEIVED`** — Authorizes customer payment at **your Amazon price** (hold only).
     2. **`SUPPLIER_RECHECK`** — Re-verifies real-time prices & stock across all retailers to select the **cheapest in-stock supplier** that satisfies your cost/margin guardrails.
     3. **`SUPPLIER_ORDER_PLACED`** — Places the purchase order at the cheapest retailer using the customer's shipping address. Includes **Automatic Failover** to the 2nd cheapest profitable retailer if the primary fails, or holds in **`NEEDS_REVIEW`** without charging the customer if no supplier is profitable.
     4. **`CUSTOMER_CONFIRMED`** — Only after the supplier PO succeeds does it capture the customer payment, notify the buyer, log carrier tracking, and credit your **Net Cut** in the financial ledger.
     5. **`IN_TRANSIT` → `OUT_FOR_DELIVERY` → `DELIVERED`** — Tracks carrier milestones end to end.

4. **📊 Earnings, Performance Analytics & Audit Trail**
   - Real-time KPIs: Gross Revenue (GMV), Supplier Spend, Amazon Fees, **Net Profit (Your Cut)**, Avg Net Margin %, ROI %, and Fulfillment Success Rate.
   - Interactive charts (Daily P&L, Profit by Retailer, Profit by Category), Top SKUs leaderboard, chronological **Order Trace Modal**, and **1-click CSV Ledger Export** (`/api/exports/ledger.csv`).

5. **🎨 3 Instant Themes**
   - Switch anytime between **☀️ White (Light)**, **🌙 Night Mode**, and **⚫ Pure Black (OLED)** — charts adapt automatically.

---

## Quick Start

```powershell
cd D:\GENERAL\PROJECTS\SmartShopping
.\.venv\Scripts\python.exe run.py
```

Open:
- **Customer Shopping Website:** **http://127.0.0.1:8010/shop**
- **Admin Control Center:** **http://127.0.0.1:8010/**
- **Swagger API Docs:** **http://127.0.0.1:8010/docs**

### Run Automated Tests

```powershell
cd D:\GENERAL\PROJECTS\SmartShopping
.\.venv\Scripts\python.exe -m pytest -v
```

---

## Architecture (Mock Sandbox → Live Production Ready)

```text
SmartShopping/
├── app/
│   ├── config.py                  # Retailer registry, Amazon category referral fees & guardrails
│   ├── database.py                # SQLite schema & realistic Canadian retail catalog seed
│   ├── models.py                  # Pydantic API schemas
│   ├── pricing.py                 # Price comparison engine, 3-tier pricing advisor & margin math
│   ├── orchestrator.py            # Order state machine, auto-failover & carrier tracking
│   ├── analytics.py               # KPIs, charts & CSV financial ledger export
│   ├── main.py                    # FastAPI REST API + Jinja2 frontend
│   └── connectors/
│       ├── base.py                # Abstract RetailerConnector & AmazonStoreConnector contracts
│       ├── mock_retailers.py      # Sandbox Canadian retailer price/PO/tracking adapter
│       └── mock_amazon.py         # Sandbox Amazon Seller Central SP-API adapter
├── templates/index.html           # 6-tab Command Center UI
├── static/                        # styles.css (White/Night/Black themes) & app.js
└── tests/test_smartshopping.py    # End-to-end automated pytest suite
```

---

## Transitioning from Mock Sandbox to Live Production

The connector layer (`app/connectors/base.py`) cleanly isolates external integrations. To switch to live operations:

1. **Amazon Seller Central SP-API:** Register a **Seller Central Professional** account (note: an Amazon Business buyer account cannot list items for sale). Copy `.env.example` to `.env` and configure `AMAZON_SELLER_ID`, `AMAZON_LWA_CLIENT_ID`, `AMAZON_LWA_CLIENT_SECRET`, and `AMAZON_LWA_REFRESH_TOKEN` (`Marketplace ID: A2EUQ1WTGCTBG2` for Canada).
2. **Retailer Price & Purchasing Feeds:** Implement concrete subclasses of `RetailerConnector` backed by authorized affiliate/partner product APIs, wholesale EDI feeds, or official procurement portals.
3. **Compliance (Amazon Drop Shipping Policy):** Ensure your live fulfillment workflow complies with Amazon's Seller-of-Record policy (your business name on packing slips/invoices, no third-party retailer branding or receipts inside packages — typically achieved via wholesale distributors or a compliant 3PL/prep center).
