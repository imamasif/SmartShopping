/* SmartShopping — Frontend Application Controller */

const state = {
  meta: null,
  settings: null,
  products: [],
  listings: [],
  orders: [],
  returns: [],
  alerts: [],
  analytics: null,
  selectedCategory: "ALL",
  searchQuery: "",
  morningOnly: false,
  selectedProductId: null,
  orderStatusFilter: "ALL",
  charts: {
    competitor: null,
    dailyPnl: null,
    retailerProfit: null,
    categoryProfit: null,
  },
};

/* ==================== UTILITIES ==================== */
const $ = (id) => document.getElementById(id);

function fmtMoney(v) {
  const n = Number(v || 0);
  return `$${n.toLocaleString("en-CA", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function fmtDateTime(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  return d.toLocaleString("en-CA", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

let toastTimer = null;
function showToast(msg, isError = false) {
  const el = $("toast");
  el.textContent = msg;
  el.style.borderColor = isError ? "var(--rose)" : "var(--emerald)";
  el.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), 4200);
}

async function api(url, opts = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  const text = await res.text();
  const data = text ? JSON.parse(text) : null;
  if (!res.ok) {
    throw new Error(data?.detail || `Request failed (${res.status})`);
  }
  return data;
}

function statusPillClass(status) {
  switch (status) {
    case "DELIVERED":
    case "ACTIVE":
    case "CUSTOMER_CONFIRMED":
      return "pill-emerald";
    case "IN_TRANSIT":
    case "OUT_FOR_DELIVERY":
      return "pill-primary";
    case "NEEDS_REVIEW":
    case "PAUSED":
      return "pill-warn";
    case "CANCELLED":
    case "DELISTED":
      return "pill-rose";
    default:
      return "pill-subtle";
  }
}

function chartPalette() {
  const styles = getComputedStyle(document.documentElement);
  return {
    text: styles.getPropertyValue("--text-secondary").trim() || "#cbd5e1",
    grid: styles.getPropertyValue("--border").trim() || "rgba(148,163,184,0.16)",
    primary: styles.getPropertyValue("--primary").trim() || "#3b82f6",
    emerald: styles.getPropertyValue("--emerald").trim() || "#10b981",
    amber: styles.getPropertyValue("--amber").trim() || "#f59e0b",
    rose: styles.getPropertyValue("--rose").trim() || "#f43f5e",
    violet: styles.getPropertyValue("--violet").trim() || "#8b5cf6",
  };
}

/* ==================== THEME SWITCHER ==================== */
function applyTheme(theme) {
  document.documentElement.setAttribute("data-theme", theme);
  localStorage.setItem("smartshopping_theme", theme);
  document.querySelectorAll(".theme-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.themeChoice === theme);
  });
  // Re-render charts so text/grid colors match the active theme
  if (state.selectedProductId) renderSelectedProduct();
  if (state.analytics) renderAnalyticsCharts();
}

/* ==================== DATA LOADERS ==================== */
async function loadAll() {
  try {
    const [meta, products, listings, orders, analytics, returns, alerts] = await Promise.all([
      api("/api/meta"),
      api("/api/products"),
      api("/api/listings"),
      api("/api/orders"),
      api("/api/analytics"),
      api("/api/returns"),
      api("/api/storefront/alerts"),
    ]);
    state.meta = meta;
    state.settings = meta.settings;
    state.products = products;
    state.listings = listings;
    state.orders = orders;
    state.analytics = analytics;
    state.returns = returns;
    state.alerts = alerts;

    if (!state.selectedProductId && products.length > 0) {
      state.selectedProductId = products[0].id;
    }

    renderMetaAndHeader();
    renderCategories();
    renderProductCatalog();
    populateStaticDropdowns();
    renderSelectedProduct();
    renderStoreListings();
    renderCheckoutSelect();
    renderOrdersTable();
    renderReturnsAndAlerts();
    renderAnalytics();
    populateSettingsForm();
  } catch (err) {
    showToast(err.message, true);
  }
}

/* ==================== RENDER: HEADER & SIDEBAR ==================== */
function renderMetaAndHeader() {
  const s = state.settings;
  const k = state.analytics?.kpis;
  $("storeNameHeading").textContent = s.amazon_store_name;
  $("marketplacePill").textContent = s.amazon_marketplace;
  $("modePill").textContent = s.mode === "live" ? "LIVE PRODUCTION" : "MOCK SANDBOX";
  $("modePill").className = `pill ${s.mode === "live" ? "pill-emerald" : "pill-demo"}`;

  if (k) {
    $("hdrNetProfit").textContent = fmtMoney(k.net_profit);
    $("hdrAvgMargin").textContent = `${k.avg_margin_pct.toFixed(1)}%`;
    $("hdrActiveListings").textContent = String(k.active_listings);
  }

  const lastScan = state.analytics?.last_scan;
  $("lastScanText").textContent = lastScan
    ? `Last scan: ${fmtDateTime(lastScan.created_at)} — ${lastScan.price_drops_found} drop(s)`
    : "No morning scan run yet.";

  // Retailer chips
  $("retailerChips").innerHTML = state.meta.retailers
    .map(
      (r) =>
        `<span class="retailer-chip"><span class="dot" style="background:${r.color}"></span>${esc(r.short)}</span>`
    )
    .join("");
}

function renderCategories() {
  const counts = {};
  state.products.forEach((p) => {
    counts[p.category] = (counts[p.category] || 0) + 1;
  });

  const html = [
    `<button class="cat-item ${state.selectedCategory === "ALL" ? "active" : ""}" data-category="ALL">
      <span>All Categories</span><span class="cat-count">${state.products.length}</span>
    </button>`,
    ...state.meta.categories.map(
      (c) => `
      <button class="cat-item ${state.selectedCategory === c.name ? "active" : ""}" data-category="${esc(c.name)}">
        <span>${esc(c.name)}</span>
        <span class="cat-count">${counts[c.name] || 0}</span>
      </button>`
    ),
  ].join("");

  $("categoryList").innerHTML = html;
  $("categoryList").querySelectorAll(".cat-item").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.selectedCategory = btn.dataset.category;
      renderCategories();
      renderProductCatalog();
    });
  });
}

function populateStaticDropdowns() {
  const retOpts = state.meta.retailers
    .map((r) => `<option value="${esc(r.id)}">${esc(r.name)}</option>`)
    .join("");
  $("quoteRetailer").innerHTML = retOpts;
  $("newQuote1Store").innerHTML = retOpts;
  $("newQuote2Store").innerHTML = retOpts;
  if (state.meta.retailers.length > 1) {
    $("newQuote2Store").selectedIndex = 1;
  }

  $("newProdCategory").innerHTML = state.meta.categories
    .map((c) => `<option value="${esc(c.name)}">${esc(c.name)} (Amz Fee ${c.referral_fee_pct}%)</option>`)
    .join("");

  const sections = state.meta.featured_sections || ["Featured Deals", "Daily Essentials"];
  $("listingFeaturedSection").innerHTML = sections
    .map((s) => `<option value="${esc(s)}">${esc(s)}</option>`)
    .join("");
}

/* ==================== RENDER: TAB 1 MORNING SOURCING ==================== */
function getFilteredProducts() {
  const q = state.searchQuery.trim().toLowerCase();
  return state.products.filter((p) => {
    if (state.selectedCategory !== "ALL" && p.category !== state.selectedCategory) return false;
    if (state.morningOnly && !p.morning_pick) return false;
    if (q && !(`${p.name} ${p.brand} ${p.sku} ${p.category}`.toLowerCase().includes(q))) return false;
    return true;
  });
}

function renderProductCatalog() {
  const list = getFilteredProducts();
  $("catalogCount").textContent = String(list.length);

  if (list.length === 0) {
    $("productList").innerHTML = `<div class="empty-state">No products match your current filter.</div>`;
    return;
  }

  if (!list.some((p) => p.id === state.selectedProductId)) {
    state.selectedProductId = list[0].id;
    renderSelectedProduct();
  }

  $("productList").innerHTML = list
    .map((p) => {
      const pr = p.pricing;
      const isListed = p.listing && p.listing.status === "ACTIVE";
      return `
        <div class="product-item ${p.id === state.selectedProductId ? "active" : ""}" data-pid="${p.id}">
          <div class="product-item-top">
            <div class="product-item-name">${p.morning_pick ? "★ " : ""}${esc(p.name)}</div>
            <span class="pill ${isListed ? "pill-emerald" : "pill-subtle"}">${isListed ? "LISTED" : "UNLISTED"}</span>
          </div>
          <div class="product-item-meta">
            <span>Min: <strong class="mono text-emerald">${fmtMoney(pr.min_price)}</strong> (${esc(pr.cheapest?.retailer_short || "—")})</span>
            <span>Spread: <strong class="mono text-amber">+${pr.spread_pct.toFixed(0)}%</strong></span>
          </div>
          <div class="product-item-meta" style="margin-top:4px;">
            <span class="mono">${esc(p.sku)}</span>
            <span>Score: <strong class="mono text-primary">${pr.opportunity_score}</strong></span>
          </div>
        </div>
      `;
    })
    .join("");

  $("productList").querySelectorAll(".product-item").forEach((el) => {
    el.addEventListener("click", () => {
      state.selectedProductId = Number(el.dataset.pid);
      renderProductCatalog();
      renderSelectedProduct();
    });
  });
}

function renderSelectedProduct() {
  const p = state.products.find((item) => item.id === state.selectedProductId);
  if (!p) {
    $("productInspector").classList.add("hidden");
    $("productInspectorEmpty").classList.remove("hidden");
    return;
  }
  $("productInspectorEmpty").classList.add("hidden");
  $("productInspector").classList.remove("hidden");

  const pr = p.pricing;
  $("inspSku").textContent = p.sku;
  $("inspCategory").textContent = p.category;
  $("inspName").textContent = p.name;
  $("inspDesc").textContent = p.description || `${p.brand} — UPC: ${p.upc || "N/A"}`;

  const isListed = p.listing && p.listing.status === "ACTIVE";
  $("inspListedBadge").textContent = isListed
    ? `LIVE ON AMAZON (${fmtMoney(p.listing.amazon_price)})`
    : p.listing
      ? `AMAZON ${p.listing.status}`
      : "NOT LISTED YET";
  $("inspListedBadge").className = `pill ${isListed ? "pill-emerald" : "pill-demo"}`;

  $("btnToggleMorningPick").textContent = p.morning_pick ? "★ In Morning List" : "☆ Add to Morning List";

  $("inspMinPrice").textContent = fmtMoney(pr.min_price);
  $("inspCheapestStore").textContent = pr.cheapest ? pr.cheapest.retailer_name : "No offers";
  $("inspMaxPrice").textContent = fmtMoney(pr.max_price);
  $("inspHighestStore").textContent = pr.highest ? pr.highest.retailer_name : "—";
  $("inspSpread").textContent = fmtMoney(pr.spread_cad);
  $("inspSpreadPct").textContent = `${pr.spread_pct.toFixed(1)}% spread`;
  $("inspOppScore").textContent = `${pr.opportunity_score} / 100`;
  $("inspSuppliersCount").textContent = `${pr.in_stock_count} of ${pr.retailer_count} in stock`;

  // Quotes Table
  $("quotesTableBody").innerHTML = pr.quotes
    .map(
      (q) => `
      <tr class="${q.is_cheapest ? "row-cheapest" : ""}">
        <td>
          <span class="dot" style="background:${q.retailer_color};margin-right:7px;"></span>
          <strong>${esc(q.retailer_name)}</strong>
          ${q.is_cheapest ? `<span class="pill pill-emerald" style="margin-left:6px;">CHEAPEST</span>` : ""}
        </td>
        <td class="mono">${fmtMoney(q.unit_price)}</td>
        <td class="mono">${q.shipping_fee > 0 ? fmtMoney(q.shipping_fee) : "Free"}</td>
        <td class="mono"><strong>${fmtMoney(q.landed_cost)}</strong></td>
        <td class="mono ${q.delta_from_cheapest === 0 ? "text-emerald" : "text-muted"}">
          ${q.delta_from_cheapest === 0 ? "Lowest" : `+${fmtMoney(q.delta_from_cheapest)}`}
        </td>
        <td>${q.delivery_days}d (${esc(q.carrier)})</td>
        <td><span class="pill ${q.in_stock ? "pill-emerald" : "pill-rose"}">${q.in_stock ? "In Stock" : "Out of Stock"}</span></td>
      </tr>`
    )
    .join("");

  // Smart Pricing Suggestions
  $("suggestionCards").innerHTML = pr.suggestions
    .map(
      (s) => `
      <div class="suggestion-card ${s.tier === "recommended" ? "recommended" : ""}" data-pick-price="${s.listing_price}">
        <div class="suggestion-tier">${esc(s.label)}</div>
        <div class="suggestion-price mono">${fmtMoney(s.listing_price)}</div>
        <div class="suggestion-meta">
          Net Cut: <strong class="mono text-emerald">${fmtMoney(s.net_profit)}</strong>
          (${s.net_margin_pct.toFixed(1)}% margin · ${s.roi_pct.toFixed(0)}% ROI)
        </div>
        <p class="suggestion-rationale">${esc(s.rationale)}</p>
      </div>`
    )
    .join("");

  $("suggestionCards").querySelectorAll(".suggestion-card").forEach((card) => {
    card.addEventListener("click", () => {
      $("decidingPrice").value = Number(card.dataset.pickPrice).toFixed(2);
      evaluateLiveDecidingPrice();
    });
  });

  // Pre-fill deciding price & guardrails
  const defaultPrice = p.listing
    ? p.listing.amazon_price
    : pr.suggestions[1]?.listing_price || Math.max(10, pr.max_price);
  const defaultMaxCost = p.listing
    ? p.listing.max_supplier_cost
    : Number((pr.min_price * (1 + (state.settings.max_price_drift_pct || 6) / 100)).toFixed(2));
  const defaultMinMargin = p.listing
    ? p.listing.min_margin_pct
    : state.settings.default_min_margin_pct || 12;

  $("decidingPrice").value = Number(defaultPrice).toFixed(2);
  $("guardrailMaxCost").value = Number(defaultMaxCost).toFixed(2);
  $("guardrailMinMargin").value = Number(defaultMinMargin).toFixed(1);
  $("listingAutoFulfill").checked = p.listing ? Boolean(p.listing.auto_fulfill) : true;
  $("listingShowOnWebsite").checked = p.listing ? Boolean(p.listing.show_on_website) : true;
  if (p.listing?.featured_section) {
    $("listingFeaturedSection").value = p.listing.featured_section;
  }

  // Return margin protection summary
  if (p.return_policy) {
    const rp = p.return_policy;
    $("inspReturnMarginPill").textContent =
      `Customer: ${rp.customer_return_window_days}d | ${rp.retailer_name}: ${rp.source_return_window_days}d | Your Buffer: ${rp.effective_buffer_days}d`;
  }

  // Media manager fields
  $("inspMediaPreview").src = p.image_url || "";
  $("mediaMainImage").value = p.image_url || "";
  $("mediaGalleryUrls").value = (p.gallery_images || []).join(", ");
  $("mediaVideoUrl").value = p.video_url || "";

  renderCompetitorChart(p);
  evaluateLiveDecidingPrice();
}

async function evaluateLiveDecidingPrice() {
  const p = state.products.find((item) => item.id === state.selectedProductId);
  const price = Number($("decidingPrice").value);
  if (!p || !price || price <= 0) return;

  try {
    const res = await api("/api/pricing/evaluate", {
      method: "POST",
      body: JSON.stringify({ product_id: p.id, listing_price: price }),
    });
    const m = res.metrics;
    const cls = m.net_profit <= 0 ? "text-rose" : m.viability === "LOW_MARGIN" ? "text-amber" : "text-emerald";
    $("liveProfitBreakdown").innerHTML = `
      <div class="profit-cell"><span>Customer Pays</span><strong class="mono">${fmtMoney(m.gross_revenue)}</strong></div>
      <div class="profit-cell"><span>Cheapest Supplier</span><strong class="mono">-${fmtMoney(m.supplier_landed_cost)}</strong></div>
      <div class="profit-cell"><span>Amz Fee (${m.referral_fee_pct}%)</span><strong class="mono">-${fmtMoney(m.amazon_fee)}</strong></div>
      <div class="profit-cell"><span>Risk + Pay Buffer</span><strong class="mono">-${fmtMoney(m.return_buffer + m.payment_overhead)}</strong></div>
      <div class="profit-cell"><span>Your Net Cut</span><strong class="mono ${cls}">${fmtMoney(m.net_profit)} (${m.net_margin_pct.toFixed(1)}%)</strong></div>
    `;
  } catch {
    $("liveProfitBreakdown").innerHTML = `<div class="muted">Enter a valid listing price above $0.</div>`;
  }
}

function renderCompetitorChart(p) {
  const ctx = $("competitorChart");
  if (state.charts.competitor) state.charts.competitor.destroy();
  const pal = chartPalette();
  const quotes = p.pricing.quotes;
  const labels = quotes.map((q) => q.retailer_short);
  const values = quotes.map((q) => q.landed_cost);
  const colors = quotes.map((q) => (q.is_cheapest ? pal.emerald : q.retailer_color));

  const targetPrice = p.listing ? p.listing.amazon_price : p.pricing.suggestions[1]?.listing_price;
  if (targetPrice) {
    labels.push("Your Amazon Price");
    values.push(targetPrice);
    colors.push(pal.amber);
  }

  state.charts.competitor = new Chart(ctx, {
    type: "bar",
    data: {
      labels,
      datasets: [
        {
          label: "Landed Price (CAD $)",
          data: values,
          backgroundColor: colors,
          borderRadius: 7,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        x: { ticks: { color: pal.text }, grid: { display: false } },
        y: {
          ticks: { color: pal.text, callback: (v) => `$${v}` },
          grid: { color: pal.grid },
        },
      },
    },
  });
}

/* ==================== RENDER: TAB 2 AMAZON STORE ==================== */
function renderStoreListings() {
  if (!state.listings.length) {
    $("storeListingsBody").innerHTML = `<tr><td colspan="9" class="empty-state">No Amazon listings yet. Publish a product from Morning Sourcing.</td></tr>`;
    return;
  }

  $("storeListingsBody").innerHTML = state.listings
    .map((l) => {
      const m = l.metrics;
      const toggleStatus = l.status === "ACTIVE" ? "PAUSED" : "ACTIVE";
      return `
        <tr>
          <td>
            <div class="mono"><strong>${esc(l.asin)}</strong></div>
            <div class="muted-xs mono">${esc(l.sku)}</div>
          </td>
          <td>
            <div style="display:flex;align-items:center;gap:10px;">
              ${l.image_url ? `<img src="${esc(l.image_url)}" alt="" style="width:42px;height:42px;object-fit:cover;border-radius:8px;border:1px solid var(--border);" />` : ""}
              <div>
                <strong>${esc(l.product_name)}</strong>
                <div class="muted-xs">${esc(l.category)} · ${esc(l.featured_section || "Featured Deals")}</div>
              </div>
            </div>
          </td>
          <td class="mono"><strong>${fmtMoney(l.amazon_price)}</strong></td>
          <td>
            <div>${esc(l.cheapest_supplier)}</div>
            <div class="mono muted-xs">${fmtMoney(l.cheapest_landed_cost)} landed</div>
          </td>
          <td class="mono ${m && m.net_profit > 0 ? "text-emerald" : "text-rose"}">
            ${m ? `${fmtMoney(m.net_profit)} (${m.net_margin_pct.toFixed(1)}%)` : "—"}
          </td>
          <td class="muted-xs mono">
            Max: ${fmtMoney(l.max_supplier_cost)}<br/>Min: ${l.min_margin_pct}%
          </td>
          <td class="mono">
            ${l.orders_fulfilled} ord<br/>
            <span class="text-emerald">${fmtMoney(l.realized_profit)}</span>
          </td>
          <td>
            <div style="display:flex;flex-direction:column;gap:4px;">
              <span class="pill ${statusPillClass(l.status)}">${esc(l.status)}</span>
              <span class="pill ${l.show_on_website ? "pill-emerald" : "pill-warn"}">${l.show_on_website ? "👁️ Visible on Site" : "🙈 Hidden on Site"}</span>
            </div>
          </td>
          <td>
            <div style="display:flex;gap:5px;flex-wrap:wrap;">
              <button class="btn btn-ghost btn-xs" onclick="editListingPrice(${l.id}, ${l.amazon_price})">Edit $</button>
              <button class="btn btn-secondary btn-xs" onclick="toggleWebsiteVisibility(${l.id}, ${!l.show_on_website})">${l.show_on_website ? "Hide on Site" : "Show on Site"}</button>
              <button class="btn btn-secondary btn-xs" onclick="toggleListingStatus(${l.id}, '${toggleStatus}')">${l.status === "ACTIVE" ? "Pause" : "Activate"}</button>
              ${l.status === "ACTIVE" ? `<button class="btn btn-emerald btn-xs" onclick="jumpToSimulate(${l.id})">Test Buy</button>` : ""}
            </div>
          </td>
        </tr>`;
    })
    .join("");
}

window.editListingPrice = async (listingId, currentPrice) => {
  const next = prompt("Enter new Amazon selling price (CAD $):", String(currentPrice));
  if (!next) return;
  const parsed = Number(next);
  if (!parsed || parsed <= 0) {
    showToast("Invalid price entered.", true);
    return;
  }
  try {
    await api(`/api/listings/${listingId}`, {
      method: "PATCH",
      body: JSON.stringify({ amazon_price: parsed }),
    });
    showToast(`Updated listing price to ${fmtMoney(parsed)}.`);
    await loadAll();
  } catch (err) {
    showToast(err.message, true);
  }
};

window.toggleListingStatus = async (listingId, nextStatus) => {
  try {
    await api(`/api/listings/${listingId}`, {
      method: "PATCH",
      body: JSON.stringify({ status: nextStatus }),
    });
    showToast(`Listing status updated to ${nextStatus}.`);
    await loadAll();
  } catch (err) {
    showToast(err.message, true);
  }
};

window.toggleWebsiteVisibility = async (listingId, show) => {
  try {
    await api(`/api/listings/${listingId}`, {
      method: "PATCH",
      body: JSON.stringify({ show_on_website: show }),
    });
    showToast(show ? "Item is now VISIBLE on Live Website (/shop)." : "Item HIDDEN from Live Website (/shop).");
    await loadAll();
  } catch (err) {
    showToast(err.message, true);
  }
};

/* ==================== RENDER: RETURNS (RMA MARGIN) & PRICE ALERTS ==================== */
function renderReturnsAndAlerts() {
  if (!state.returns.length) {
    $("returnsTableBody").innerHTML = `<tr><td colspan="7" class="empty-state">No return requests yet. Shoppers can initiate an easy return from /shop → Orders & Returns.</td></tr>`;
  } else {
    $("returnsTableBody").innerHTML = state.returns
      .map((r) => {
        const btns = [];
        if (r.status === "REQUESTED") {
          btns.push(`<button class="btn btn-primary btn-xs" onclick="advanceRma(${r.id}, 'approve_label')">Approve &amp; Send Label</button>`);
          btns.push(`<button class="btn btn-danger btn-xs" onclick="advanceRma(${r.id}, 'reject')">Reject</button>`);
        } else if (r.status === "APPROVED_LABEL_SENT") {
          btns.push(`<button class="btn btn-secondary btn-xs" onclick="advanceRma(${r.id}, 'mark_received_from_customer')">Mark Received</button>`);
        } else if (r.status === "RECEIVED_FROM_CUSTOMER") {
          btns.push(`<button class="btn btn-primary btn-xs" onclick="advanceRma(${r.id}, 'mark_returned_to_source')">Return to Source Store</button>`);
        } else if (r.status === "RETURNED_TO_SOURCE") {
          btns.push(`<button class="btn btn-emerald btn-xs" onclick="advanceRma(${r.id}, 'issue_refund_close')">Refund &amp; Close</button>`);
        }

        return `
          <tr>
            <td>
              <strong class="mono">${esc(r.rma_number)}</strong>
              <div class="muted-xs mono">${esc(r.order_number)}</div>
              <div class="muted-xs mono">Label: ${esc(r.return_label_code)}</div>
            </td>
            <td>
              <strong>${esc(r.product_name)}</strong>
              <div class="muted-xs">${esc(r.customer_name)} (${esc(r.customer_email)})</div>
              <div class="muted-xs">Reason: ${esc(r.reason)}</div>
            </td>
            <td>
              <div>${esc(r.supplier_retailer_name || "—")}</div>
              <div class="muted-xs mono">${esc(r.supplier_po_id || "—")}</div>
            </td>
            <td class="mono muted-xs">
              Customer: <strong>${r.customer_return_window_days}d</strong> (due ${r.customer_return_deadline.slice(0, 10)})<br/>
              Source: <strong>${r.source_return_window_days}d</strong> (due ${r.source_return_deadline.slice(0, 10)})<br/>
              <span class="text-emerald">Protected Buffer: ${r.buffer_days} days</span>
            </td>
            <td class="mono"><strong>${fmtMoney(r.refund_amount)}</strong></td>
            <td><span class="pill ${r.status === "REFUNDED_CLOSED" ? "pill-emerald" : r.status === "REJECTED" ? "pill-rose" : "pill-warn"}">${esc(r.status)}</span></td>
            <td><div style="display:flex;gap:5px;flex-wrap:wrap;">${btns.join("") || "<span class='muted-xs'>Complete</span>"}</div></td>
          </tr>`;
      })
      .join("");
  }

  if (!state.alerts.length) {
    $("adminAlertsTableBody").innerHTML = `<tr><td colspan="6" class="empty-state">No customer price-drop alerts yet.</td></tr>`;
  } else {
    $("adminAlertsTableBody").innerHTML = state.alerts
      .map(
        (a) => `
        <tr>
          <td><strong>${esc(a.product_name)}</strong><div class="muted-xs mono">${esc(a.sku)}</div></td>
          <td>${esc(a.customer_email)}</td>
          <td class="mono">${fmtMoney(a.current_price)}</td>
          <td class="mono text-amber"><strong>≤ ${fmtMoney(a.target_price)}</strong></td>
          <td><span class="pill ${a.status === "TRIGGERED" ? "pill-emerald" : "pill-warn"}">${esc(a.status)}</span></td>
          <td>
            ${a.status === "ACTIVE"
              ? `<button class="btn btn-emerald btn-xs" onclick="matchAlertTarget(${a.listing_id}, ${a.target_price})">Match ${fmtMoney(a.target_price)} &amp; Notify</button>`
              : `<span class="muted-xs">Notified at ${fmtMoney(a.triggered_price)}</span>`}
          </td>
        </tr>`
      )
      .join("");
  }
}

window.advanceRma = async (returnId, action) => {
  try {
    const res = await api(`/api/returns/${returnId}/action`, {
      method: "POST",
      body: JSON.stringify({ action }),
    });
    showToast(`RMA ${res.rma_number} → ${res.status}`);
    await loadAll();
  } catch (err) {
    showToast(err.message, true);
  }
};

window.matchAlertTarget = async (listingId, targetPrice) => {
  try {
    const res = await api(`/api/listings/${listingId}`, {
      method: "PATCH",
      body: JSON.stringify({ amazon_price: targetPrice }),
    });
    showToast(`Price updated to ${fmtMoney(targetPrice)} — ${res.alerts_triggered} customer alert(s) triggered!`);
    await loadAll();
  } catch (err) {
    showToast(err.message, true);
  }
};

window.jumpToSimulate = (listingId) => {
  switchTab("checkout");
  $("simListingSelect").value = String(listingId);
};

/* ==================== RENDER: TAB 3 CHECKOUT SIMULATOR ==================== */
function renderCheckoutSelect() {
  const active = state.listings.filter((l) => l.status === "ACTIVE");
  if (!active.length) {
    $("simListingSelect").innerHTML = `<option value="">No active Amazon listings — publish one first</option>`;
    return;
  }
  $("simListingSelect").innerHTML = active
    .map(
      (l) =>
        `<option value="${l.id}">${esc(l.product_name)} — ${fmtMoney(l.amazon_price)} (Cheapest: ${esc(l.cheapest_supplier)} ${fmtMoney(l.cheapest_landed_cost)})</option>`
    )
    .join("");
}

function renderOrderTraceHtml(order) {
  return `
    <div class="kpi-mini-grid" style="margin-top:0;">
      <div class="kpi-mini">
        <span class="kpi-mini-label">Order / Amazon ID</span>
        <strong class="mono">${esc(order.order_number)}</strong>
        <span class="muted-xs mono">${esc(order.amazon_order_id)}</span>
      </div>
      <div class="kpi-mini">
        <span class="kpi-mini-label">Customer Charged</span>
        <strong class="mono">${fmtMoney(order.customer_total_paid)}</strong>
        <span class="muted-xs">${esc(order.payment_status)} · ${esc(order.payment_method_label)}</span>
      </div>
      <div class="kpi-mini">
        <span class="kpi-mini-label">Supplier Paid</span>
        <strong class="mono">${order.supplier_total_cost > 0 ? fmtMoney(order.supplier_total_cost) : "Not Placed"}</strong>
        <span class="muted-xs">${esc(order.supplier_retailer_name || "Pending")} ${order.supplier_po_id ? `(${esc(order.supplier_po_id)})` : ""}</span>
      </div>
      <div class="kpi-mini">
        <span class="kpi-mini-label">Your Net Cut</span>
        <strong class="mono ${order.net_profit > 0 ? "text-emerald" : "text-amber"}">${fmtMoney(order.net_profit)}</strong>
        <span class="muted-xs">${order.net_margin_pct.toFixed(1)}% margin · Fee ${fmtMoney(order.amazon_fee)}</span>
      </div>
    </div>

    <div style="margin-top:12px;display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px;padding:10px 12px;background:var(--bg-subtle);border-radius:10px;border:1px solid var(--border);font-size:0.82rem;">
      <div>
        <strong>Ship To:</strong> ${esc(order.customer_name)} — ${esc(order.shipping_street)}, ${esc(order.shipping_city)}, ${esc(order.shipping_province)} ${esc(order.shipping_postal_code)}
      </div>
      <div>
        <strong>Carrier:</strong> ${esc(order.carrier || "TBD")} · <span class="mono">${esc(order.tracking_number || "—")}</span>
      </div>
    </div>

    <div style="margin-top:14px;display:flex;justify-content:space-between;align-items:center;">
      <h4 style="font-size:0.9rem;">Chronological End-to-End Audit Timeline</h4>
      <span class="pill ${statusPillClass(order.status)}">${esc(order.status)}</span>
    </div>
    <div class="timeline">
      ${(order.events || [])
        .map(
          (ev) => `
        <div class="timeline-item ${esc(ev.status)}">
          <div class="timeline-top">
            <span class="timeline-stage">${esc(ev.stage)} · <span class="muted">${esc(ev.actor)}</span></span>
            <span class="muted mono">${fmtDateTime(ev.created_at)}</span>
          </div>
          <div class="timeline-msg">${esc(ev.message)}</div>
        </div>`
        )
        .join("")}
    </div>
  `;
}

/* ==================== RENDER: TAB 4 ORDERS & TRACE ==================== */
function renderOrdersTable() {
  const list =
    state.orderStatusFilter === "ALL"
      ? state.orders
      : state.orders.filter((o) => o.status === state.orderStatusFilter);

  if (!list.length) {
    $("ordersTableBody").innerHTML = `<tr><td colspan="9" class="empty-state">No orders in this status filter.</td></tr>`;
    return;
  }

  $("ordersTableBody").innerHTML = list
    .map((o) => {
      const canAdvance = ["CUSTOMER_CONFIRMED", "IN_TRANSIT", "OUT_FOR_DELIVERY"].includes(o.status);
      const canRetry = o.status === "NEEDS_REVIEW";
      const canCancel = !["DELIVERED", "CANCELLED"].includes(o.status);
      return `
        <tr>
          <td>
            <strong class="mono">${esc(o.order_number)}</strong>
            <div class="muted-xs mono">${esc(o.amazon_order_id)}</div>
            <div class="muted-xs">${fmtDateTime(o.created_at)}</div>
          </td>
          <td>
            <strong>${o.quantity}x</strong> ${esc(o.product_name)}
            <div class="muted-xs mono">${esc(o.sku)}</div>
          </td>
          <td>
            <div>${esc(o.customer_name)}</div>
            <div class="muted-xs">${esc(o.shipping_city)}, ${esc(o.shipping_province)}</div>
          </td>
          <td class="mono">
            <strong>${fmtMoney(o.customer_total_paid)}</strong>
            <div class="muted-xs">${esc(o.payment_status)}</div>
          </td>
          <td>
            <div>${esc(o.supplier_retailer_name || "Awaiting Supplier")}</div>
            <div class="mono muted-xs">${o.supplier_total_cost > 0 ? fmtMoney(o.supplier_total_cost) : "—"} ${o.supplier_po_id ? `· ${esc(o.supplier_po_id)}` : ""}</div>
          </td>
          <td class="mono muted-xs">
            Amz: ${fmtMoney(o.amazon_fee)}<br/>Buf: ${fmtMoney(o.overhead_buffer)}
          </td>
          <td class="mono ${o.net_profit > 0 ? "text-emerald" : "text-amber"}">
            <strong>${fmtMoney(o.net_profit)}</strong>
            <div class="muted-xs">${o.net_margin_pct.toFixed(1)}%</div>
          </td>
          <td>
            <span class="pill ${statusPillClass(o.status)}">${esc(o.status)}</span>
            ${o.tracking_number ? `<div class="muted-xs mono" style="margin-top:3px;">${esc(o.tracking_number)}</div>` : ""}
          </td>
          <td>
            <div style="display:flex;gap:5px;flex-wrap:wrap;">
              <button class="btn btn-secondary btn-xs" onclick="openOrderTrace(${o.id})">Trace</button>
              ${canAdvance ? `<button class="btn btn-primary btn-xs" onclick="runOrderAction(${o.id}, 'advance_tracking')">Next Track →</button>` : ""}
              ${canRetry ? `<button class="btn btn-emerald btn-xs" onclick="runOrderAction(${o.id}, 'retry_fulfillment')">Retry PO</button>` : ""}
              ${canCancel ? `<button class="btn btn-danger btn-xs" onclick="runOrderAction(${o.id}, 'cancel_and_refund')">Cancel</button>` : ""}
            </div>
          </td>
        </tr>`;
    })
    .join("");
}

window.openOrderTrace = async (orderId) => {
  try {
    const order = await api(`/api/orders/${orderId}`);
    $("traceModalTitle").textContent = `${order.order_number} — ${order.product_name}`;
    $("traceModalSubtitle").textContent = `Amazon Order ${order.amazon_order_id} · Created ${fmtDateTime(order.created_at)}`;
    $("traceModalBody").innerHTML = renderOrderTraceHtml(order);
    $("orderTraceModal").classList.remove("hidden");
  } catch (err) {
    showToast(err.message, true);
  }
};

window.runOrderAction = async (orderId, action) => {
  try {
    const updated = await api(`/api/orders/${orderId}/action`, {
      method: "POST",
      body: JSON.stringify({ action }),
    });
    showToast(`Order ${updated.order_number} → ${updated.status}`);
    await loadAll();
  } catch (err) {
    showToast(err.message, true);
  }
};

/* ==================== RENDER: TAB 5 ANALYTICS ==================== */
function renderAnalytics() {
  const a = state.analytics;
  if (!a) return;
  const k = a.kpis;

  const cards = [
    { label: "Gross Revenue (GMV)", val: fmtMoney(k.gross_revenue), sub: `${k.fulfilled_orders} fulfilled orders`, cls: "" },
    { label: "Supplier Spend", val: fmtMoney(k.supplier_spend), sub: "Paid to cheapest stores", cls: "" },
    { label: "Amazon Fees & Buffer", val: fmtMoney(k.amazon_fees + k.overhead_buffers), sub: `Amz ${fmtMoney(k.amazon_fees)}`, cls: "" },
    { label: "Net Profit (Your Cut)", val: fmtMoney(k.net_profit), sub: `ROI ${k.roi_pct.toFixed(1)}%`, cls: "text-emerald" },
    { label: "Avg Net Margin", val: `${k.avg_margin_pct.toFixed(1)}%`, sub: `Avg market spread ${k.avg_spread_pct.toFixed(1)}%`, cls: "text-primary" },
    { label: "Fulfillment Success", val: `${k.success_rate_pct.toFixed(1)}%`, sub: `${k.needs_review_orders} review · ${k.cancelled_orders} cancelled`, cls: "text-amber" },
  ];

  $("analyticsKpiGrid").innerHTML = cards
    .map(
      (c) => `
      <div class="kpi-card">
        <div class="kpi-card-label">${c.label}</div>
        <div class="kpi-card-val mono ${c.cls}">${c.val}</div>
        <div class="kpi-card-sub">${c.sub}</div>
      </div>`
    )
    .join("");

  $("topSkusBody").innerHTML = (a.top_skus || [])
    .map(
      (s) => `
      <tr>
        <td><strong>${esc(s.product_name)}</strong><div class="muted-xs mono">${esc(s.sku)}</div></td>
        <td class="mono">${s.units_sold}</td>
        <td class="mono">${fmtMoney(s.revenue)}</td>
        <td class="mono">${fmtMoney(s.supplier_cost)}</td>
        <td class="mono text-emerald"><strong>${fmtMoney(s.net_profit)}</strong></td>
      </tr>`
    )
    .join("") || `<tr><td colspan="5" class="empty-state">No fulfilled orders yet.</td></tr>`;

  renderAnalyticsCharts();
}

function renderAnalyticsCharts() {
  const a = state.analytics;
  if (!a) return;
  const pal = chartPalette();

  // 1. Daily P&L
  if (state.charts.dailyPnl) state.charts.dailyPnl.destroy();
  state.charts.dailyPnl = new Chart($("dailyPnlChart"), {
    type: "bar",
    data: {
      labels: a.daily_series.map((d) => d.date),
      datasets: [
        { label: "Revenue ($)", data: a.daily_series.map((d) => d.revenue), backgroundColor: pal.primary, borderRadius: 6 },
        { label: "Supplier Cost ($)", data: a.daily_series.map((d) => d.supplier_cost), backgroundColor: pal.amber, borderRadius: 6 },
        { label: "Net Profit ($)", data: a.daily_series.map((d) => d.net_profit), backgroundColor: pal.emerald, borderRadius: 6 },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { labels: { color: pal.text } } },
      scales: {
        x: { ticks: { color: pal.text }, grid: { display: false } },
        y: { ticks: { color: pal.text, callback: (v) => `$${v}` }, grid: { color: pal.grid } },
      },
    },
  });

  // 2. Profit by Retailer
  if (state.charts.retailerProfit) state.charts.retailerProfit.destroy();
  state.charts.retailerProfit = new Chart($("retailerProfitChart"), {
    type: "doughnut",
    data: {
      labels: a.by_retailer.map((r) => r.retailer_name),
      datasets: [
        {
          data: a.by_retailer.map((r) => r.net_profit),
          backgroundColor: a.by_retailer.map((r) => r.color),
          borderWidth: 0,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { position: "right", labels: { color: pal.text } } },
    },
  });

  // 3. Profit by Category
  if (state.charts.categoryProfit) state.charts.categoryProfit.destroy();
  state.charts.categoryProfit = new Chart($("categoryProfitChart"), {
    type: "bar",
    data: {
      labels: a.by_category.map((c) => c.category),
      datasets: [
        {
          label: "Net Profit (CAD $)",
          data: a.by_category.map((c) => c.net_profit),
          backgroundColor: pal.violet,
          borderRadius: 6,
        },
      ],
    },
    options: {
      indexAxis: "y",
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        x: { ticks: { color: pal.text, callback: (v) => `$${v}` }, grid: { color: pal.grid } },
        y: { ticks: { color: pal.text }, grid: { display: false } },
      },
    },
  });
}

/* ==================== RENDER: TAB 6 SETTINGS ==================== */
function populateSettingsForm() {
  const s = state.settings;
  if (!s) return;
  $("setStoreName").value = s.amazon_store_name || "";
  $("setSellerId").value = s.amazon_seller_id || "";
  $("setMinMargin").value = s.default_min_margin_pct;
  $("setTargetMargin").value = s.target_margin_pct;
  $("setRiskBuffer").value = s.return_risk_buffer_pct;
  $("setPayOverhead").value = s.payment_overhead_pct;
  $("setMaxDrift").value = s.max_price_drift_pct;
  $("setReturnBuffer").value = s.return_buffer_days ?? 8;
  $("setMaxCustomerReturn").value = s.max_customer_return_days ?? 30;
  $("setFreeShipThresh").value = s.storefront_free_shipping_threshold ?? 50;
  $("setAutoFulfill").checked = Boolean(s.auto_fulfill_enabled);
  $("setAutoFailover").checked = Boolean(s.auto_failover_enabled);
}

/* ==================== TAB NAVIGATION ==================== */
function switchTab(tabName) {
  document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tabName));
  document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tabName}`));
  if (tabName === "analytics") renderAnalyticsCharts();
}

/* ==================== EVENT LISTENERS ==================== */
function bindEvents() {
  // Theme switcher
  document.querySelectorAll(".theme-btn").forEach((btn) => {
    btn.addEventListener("click", () => applyTheme(btn.dataset.themeChoice));
  });

  // Tabs
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  // Morning Price Scan
  $("btnMorningScan").addEventListener("click", async () => {
    const btn = $("btnMorningScan");
    btn.disabled = true;
    btn.textContent = "⏳ Scanning 7 Canadian Retailers...";
    try {
      const res = await api("/api/scan/morning", { method: "POST" });
      showToast(res.summary);
      await loadAll();
    } catch (err) {
      showToast(err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = "🔄 Run Morning Price Scan";
    }
  });

  // Search & Morning Picks filter
  $("sourcingSearch").addEventListener("input", (e) => {
    state.searchQuery = e.target.value;
    renderProductCatalog();
  });
  $("filterMorningOnly").addEventListener("change", (e) => {
    state.morningOnly = e.target.checked;
    renderProductCatalog();
  });

  // Morning Pick Star Toggle
  $("btnToggleMorningPick").addEventListener("click", async () => {
    const p = state.products.find((item) => item.id === state.selectedProductId);
    if (!p) return;
    try {
      await api(`/api/products/${p.id}/morning-pick`, {
        method: "PUT",
        body: JSON.stringify({ morning_pick: !p.morning_pick }),
      });
      await loadAll();
    } catch (err) {
      showToast(err.message, true);
    }
  });

  // Inline Quote Form
  $("btnToggleAddQuote").addEventListener("click", () => {
    $("addQuoteForm").classList.toggle("hidden");
  });
  $("addQuoteForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!state.selectedProductId) return;
    try {
      await api(`/api/products/${state.selectedProductId}/quotes`, {
        method: "POST",
        body: JSON.stringify({
          retailer_id: $("quoteRetailer").value,
          unit_price: Number($("quoteUnitPrice").value),
          shipping_fee: Number($("quoteShipping").value || 0),
          delivery_days: Number($("quoteDays").value || 2),
          in_stock: $("quoteInStock").checked,
        }),
      });
      $("addQuoteForm").classList.add("hidden");
      $("quoteUnitPrice").value = "";
      showToast("Retailer quote updated & price comparison recalculated.");
      await loadAll();
    } catch (err) {
      showToast(err.message, true);
    }
  });

  // Live deciding price recalculation
  $("decidingPrice").addEventListener("input", evaluateLiveDecidingPrice);

  // Publish to Amazon Store & Website
  $("publishListingForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!state.selectedProductId) return;
    try {
      const res = await api("/api/listings/publish", {
        method: "POST",
        body: JSON.stringify({
          product_id: state.selectedProductId,
          amazon_price: Number($("decidingPrice").value),
          max_supplier_cost: Number($("guardrailMaxCost").value),
          min_margin_pct: Number($("guardrailMinMargin").value),
          auto_fulfill: $("listingAutoFulfill").checked,
          show_on_website: $("listingShowOnWebsite").checked,
          featured_section: $("listingFeaturedSection").value || "Featured Deals",
        }),
      });
      const siteMsg = res.show_on_website ? "and LIVE on /shop" : "(hidden on /shop)";
      const alertMsg = res.alerts_triggered ? ` · 🔔 ${res.alerts_triggered} price alert(s) triggered!` : "";
      showToast(`Published ASIN ${res.asin} at ${fmtMoney(res.amazon_price)} ${siteMsg}${alertMsg}`);
      await loadAll();
    } catch (err) {
      showToast(err.message, true);
    }
  });

  // Extract Source Media from Retailer URL
  $("btnExtractMedia").addEventListener("click", async () => {
    const url = $("mediaExtractUrl").value.trim();
    if (!url) {
      showToast("Paste a product page URL first.", true);
      return;
    }
    const btn = $("btnExtractMedia");
    btn.disabled = true;
    btn.textContent = "⏳ Extracting...";
    try {
      const res = await api("/api/media/extract", {
        method: "POST",
        body: JSON.stringify({ source_url: url }),
      });
      if (res.image_url) {
        $("mediaMainImage").value = res.image_url;
        $("inspMediaPreview").src = res.image_url;
      }
      if (res.gallery_images?.length) $("mediaGalleryUrls").value = res.gallery_images.join(", ");
      if (res.video_url) $("mediaVideoUrl").value = res.video_url;
      showToast(res.message, !res.fetched);
    } catch (err) {
      showToast(err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = "🔍 Extract Source Media";
    }
  });

  // Save Product Media to Website
  $("mediaUpdateForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!state.selectedProductId) return;
    try {
      const gallery = $("mediaGalleryUrls")
        .value.split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      await api(`/api/products/${state.selectedProductId}/media`, {
        method: "PUT",
        body: JSON.stringify({
          image_url: $("mediaMainImage").value.trim(),
          gallery_images: gallery,
          video_url: $("mediaVideoUrl").value.trim(),
        }),
      });
      showToast("Product images & video updated on live website (/shop)!");
      await loadAll();
    } catch (err) {
      showToast(err.message, true);
    }
  });

  // Store quick simulate
  $("btnQuickSimFromStore").addEventListener("click", () => switchTab("checkout"));

  // Checkout Simulator Form
  $("checkoutForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const order = await api("/api/orders", {
        method: "POST",
        body: JSON.stringify({
          listing_id: Number($("simListingSelect").value),
          quantity: Number($("simQty").value),
          customer_name: $("simCustomerName").value,
          customer_email: $("simCustomerEmail").value,
          shipping_street: $("simStreet").value,
          shipping_city: $("simCity").value,
          shipping_province: $("simProvince").value,
          shipping_postal_code: $("simPostal").value,
          payment_method_label: $("simPaymentLabel").value,
          simulate_primary_supplier_failure: $("simFailPrimary").checked,
        }),
      });
      $("liveOrderResult").className = "";
      $("liveOrderResult").innerHTML = renderOrderTraceHtml(order);
      showToast(`Order ${order.order_number} processed → ${order.status} (Net Cut: ${fmtMoney(order.net_profit)})`);
      await loadAll();
    } catch (err) {
      showToast(err.message, true);
    }
  });

  // 1-Click Random Customer Order
  $("btnSimulateRandomOrder").addEventListener("click", async () => {
    try {
      const order = await api("/api/orders/simulate", {
        method: "POST",
        body: JSON.stringify({
          simulate_primary_supplier_failure: $("simFailPrimary").checked,
        }),
      });
      $("liveOrderResult").className = "";
      $("liveOrderResult").innerHTML = renderOrderTraceHtml(order);
      showToast(`Random Order ${order.order_number} → ${order.status} (Cut: ${fmtMoney(order.net_profit)})`);
      await loadAll();
    } catch (err) {
      showToast(err.message, true);
    }
  });

  // Order Status Filter Pills
  $("orderStatusFilters").querySelectorAll(".pill-filter").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.orderStatusFilter = btn.dataset.status;
      $("orderStatusFilters").querySelectorAll(".pill-filter").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      renderOrdersTable();
    });
  });

  // Trace Modal close
  $("btnCloseTraceModal").addEventListener("click", () => $("orderTraceModal").classList.add("hidden"));
  $("orderTraceModal").addEventListener("click", (e) => {
    if (e.target.id === "orderTraceModal") $("orderTraceModal").classList.add("hidden");
  });

  // Add Product Modal
  const closeAddProd = () => $("addProductModal").classList.add("hidden");
  $("btnOpenAddProduct").addEventListener("click", () => $("addProductModal").classList.remove("hidden"));
  $("btnCloseAddProduct").addEventListener("click", closeAddProd);
  $("btnCancelAddProduct").addEventListener("click", closeAddProd);
  $("addProductForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const created = await api("/api/products", {
        method: "POST",
        body: JSON.stringify({
          sku: $("newProdSku").value.trim(),
          brand: $("newProdBrand").value.trim(),
          name: $("newProdName").value.trim(),
          category: $("newProdCategory").value,
          upc: $("newProdUpc").value.trim(),
          description: $("newProdDesc").value.trim(),
          morning_pick: true,
          quotes: [
            { retailer_id: $("newQuote1Store").value, unit_price: Number($("newQuote1Price").value), shipping_fee: 0, in_stock: true, delivery_days: 2 },
            { retailer_id: $("newQuote2Store").value, unit_price: Number($("newQuote2Price").value), shipping_fee: 0, in_stock: true, delivery_days: 3 },
          ],
        }),
      });
      closeAddProd();
      $("addProductForm").reset();
      state.selectedProductId = created.id;
      showToast(`Added ${created.name} to sourcing catalog!`);
      await loadAll();
    } catch (err) {
      showToast(err.message, true);
    }
  });

  // Settings Form
  $("settingsForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/settings", {
        method: "PUT",
        body: JSON.stringify({
          amazon_store_name: $("setStoreName").value.trim(),
          amazon_seller_id: $("setSellerId").value.trim(),
          default_min_margin_pct: Number($("setMinMargin").value),
          target_margin_pct: Number($("setTargetMargin").value),
          return_risk_buffer_pct: Number($("setRiskBuffer").value),
          payment_overhead_pct: Number($("setPayOverhead").value),
          max_price_drift_pct: Number($("setMaxDrift").value),
          return_buffer_days: Number($("setReturnBuffer").value),
          max_customer_return_days: Number($("setMaxCustomerReturn").value),
          storefront_free_shipping_threshold: Number($("setFreeShipThresh").value),
          auto_fulfill_enabled: $("setAutoFulfill").checked,
          auto_failover_enabled: $("setAutoFailover").checked,
        }),
      });
      showToast("Guardrail & store settings saved!");
      await loadAll();
    } catch (err) {
      showToast(err.message, true);
    }
  });
}

/* ==================== BOOT ==================== */
document.addEventListener("DOMContentLoaded", () => {
  const savedTheme = localStorage.getItem("smartshopping_theme") || "night";
  applyTheme(savedTheme);
  bindEvents();
  loadAll();
});
