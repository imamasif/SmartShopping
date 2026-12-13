/* SmartShopping Customer Storefront Controller (/shop) */

const SESSION_KEY = "smartshopping_customer_session";
function getSessionId() {
  let sid = localStorage.getItem(SESSION_KEY);
  if (!sid) {
    sid = "shopper-" + Math.random().toString(36).slice(2, 11);
    localStorage.setItem(SESSION_KEY, sid);
  }
  return sid;
}

const shop = {
  sessionId: getSessionId(),
  catalog: null,
  items: [],
  cart: { items: [], total_quantity: 0, subtotal: 0, shipping_fee: 0, free_shipping_threshold: 50, amount_to_free_shipping: 50 },
  wishlist: [],
  alerts: [],
  taxRates: { ON: 0.13, BC: 0.12, AB: 0.05, QC: 0.14975, NS: 0.15, MB: 0.12, SK: 0.11 },
  selectedCategory: "ALL",
  selectedSection: "ALL",
  search: "",
  sort: "featured",
  checkoutStep: 1,
};

const $ = (id) => document.getElementById(id);
const fmt = (n) => `$${Number(n || 0).toLocaleString("en-CA", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const esc = (s) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

let toastTimer = null;
function toast(msg, isError = false) {
  const el = $("shopToast");
  el.textContent = msg;
  el.style.borderColor = isError ? "var(--rose)" : "var(--emerald)";
  el.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add("hidden"), 3800);
}

async function api(url, opts = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  const text = await res.text();
  const data = text ? JSON.parse(text) : null;
  if (!res.ok) throw new Error(data?.detail || `Error (${res.status})`);
  return data;
}

/* ==================== THEME ==================== */
function setTheme(theme) {
  document.documentElement.setAttribute("data-theme", theme);
  localStorage.setItem("smartshopping_shop_theme", theme);
  document.querySelectorAll(".seg-btn").forEach((b) => b.classList.toggle("active", b.dataset.themeChoice === theme));
}

/* ==================== LOAD DATA ==================== */
async function refreshStorefront() {
  try {
    const params = new URLSearchParams();
    if (shop.selectedCategory !== "ALL") params.set("category", shop.selectedCategory);
    if (shop.selectedSection !== "ALL") params.set("section", shop.selectedSection);
    if (shop.search.trim()) params.set("search", shop.search.trim());
    params.set("sort", shop.sort);

    const [catalog, cart, wishlist, alerts, meta] = await Promise.all([
      api(`/api/storefront/catalog?${params.toString()}`),
      api(`/api/storefront/cart?session_id=${encodeURIComponent(shop.sessionId)}`),
      api(`/api/storefront/wishlist?session_id=${encodeURIComponent(shop.sessionId)}`),
      api(`/api/storefront/alerts?session_id=${encodeURIComponent(shop.sessionId)}`),
      api("/api/meta"),
    ]);

    shop.catalog = catalog;
    shop.items = catalog.items || [];
    shop.cart = cart;
    shop.wishlist = wishlist;
    shop.alerts = alerts;
    if (meta?.province_tax_rates) shop.taxRates = meta.province_tax_rates;

    $("shopBrandName").textContent = catalog.store_name || "SmartShopping";
    $("promoFreeShip").textContent = fmt(catalog.free_shipping_threshold);

    renderCategories(meta.categories.map((c) => c.name));
    renderSections(catalog.sections || []);
    renderProductGrid();
    renderBadges();
    renderCartDrawer();
    renderWishlistDrawer();
    renderAlertsDrawer();
  } catch (err) {
    toast(err.message, true);
  }
}

/* ==================== RENDER NAV & CATALOG ==================== */
function renderCategories(categories) {
  const all = ["ALL", ...categories];
  $("shopCategoryBar").innerHTML = all
    .map(
      (cat) => `
      <button class="cat-pill ${shop.selectedCategory === cat ? "active" : ""}" data-cat="${esc(cat)}">
        ${cat === "ALL" ? "All Departments" : esc(cat)}
      </button>`
    )
    .join("");
  $("shopCategoryBar").querySelectorAll(".cat-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      shop.selectedCategory = btn.dataset.cat;
      refreshStorefront();
    });
  });
}

function renderSections(sections) {
  const all = ["ALL", ...sections];
  $("sectionPills").innerHTML = all
    .map(
      (sec) => `
      <button class="sec-pill ${shop.selectedSection === sec ? "active" : ""}" data-sec="${esc(sec)}">
        ${sec === "ALL" ? "✨ All Sections" : esc(sec)}
      </button>`
    )
    .join("");
  $("sectionPills").querySelectorAll(".sec-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      shop.selectedSection = btn.dataset.sec;
      refreshStorefront();
    });
  });
}

function renderProductGrid() {
  $("resultsSummary").textContent = `Showing ${shop.items.length} item(s)`;
  if (!shop.items.length) {
    $("shopProductGrid").innerHTML = `
      <div class="empty-box" style="grid-column:1/-1;">
        <h3>No products match your filter</h3>
        <p class="muted-sm" style="margin-top:6px;">Try another category, or ask Admin to publish &amp; unhide more items.</p>
      </div>`;
    return;
  }

  const wishSet = new Set(shop.wishlist.map((w) => w.listing_id));

  $("shopProductGrid").innerHTML = shop.items
    .map((it) => {
      const isWished = wishSet.has(it.listing_id);
      const stars = "★".repeat(Math.round(it.rating)) + "☆".repeat(5 - Math.round(it.rating));
      return `
        <article class="product-card">
          <div class="product-media-wrap" onclick="openProductDetail(${it.listing_id})">
            <img src="${esc(it.image_url)}" alt="${esc(it.name)}" loading="lazy" />
            <div class="media-badges-top">
              ${it.savings_pct >= 5 ? `<span class="m-badge m-badge-rose">Save ${it.savings_pct}%</span>` : ""}
              ${it.video_url ? `<span class="media-badge-video">▶ Video</span>` : ""}
            </div>
            <button class="wish-fab ${isWished ? "saved" : ""}" onclick="event.stopPropagation(); toggleWishlist(${it.listing_id})" aria-label="Toggle wishlist" title="Save to Wishlist">
              ${isWished ? "❤️" : "🤍"}
            </button>
          </div>
          <div class="product-body">
            <div class="product-meta-row">
              <span>${esc(it.brand)} · ${esc(it.category)}</span>
              <span title="${it.rating} out of 5">${stars} (${it.review_count})</span>
            </div>
            <h3 class="product-title" onclick="openProductDetail(${it.listing_id})">${esc(it.name)}</h3>
            <div class="price-row">
              <span class="price-now mono">${fmt(it.price)}</span>
              ${it.compare_at_price > it.price ? `<span class="price-was mono">${fmt(it.compare_at_price)}</span>` : ""}
            </div>
            <div class="policy-line">↩️ ${esc(it.return_badge)} · 🚚 ${it.delivery_days}-day est.</div>
            <div class="card-actions">
              <button class="m-btn m-btn-primary m-btn-sm" onclick="addToCart(${it.listing_id}, 1)">+ Add to Cart</button>
              <button class="m-btn m-btn-outline m-btn-sm" onclick="openPriceAlertModal(${it.listing_id})" title="Notify me when price drops">🔔</button>
            </div>
          </div>
        </article>`;
    })
    .join("");
}

function renderBadges() {
  $("badgeCart").textContent = String(shop.cart.total_quantity || 0);

  const wCount = shop.wishlist.length;
  $("badgeWishlist").textContent = String(wCount);
  $("badgeWishlist").classList.toggle("hidden", wCount === 0);

  const triggered = shop.alerts.filter((a) => a.status === "TRIGGERED");
  const aCount = shop.alerts.length;
  $("badgeAlerts").textContent = String(aCount);
  $("badgeAlerts").classList.toggle("hidden", aCount === 0);

  if (triggered.length > 0) {
    $("triggeredAlertBanner").classList.remove("hidden");
    const first = triggered[0];
    $("triggeredAlertText").textContent = `🔔 Price Alert Hit! "${first.product_name}" is now ${fmt(first.triggered_price)} (your target: ${fmt(first.target_price)})` +
      (triggered.length > 1 ? ` + ${triggered.length - 1} more alert(s)` : "");
  } else {
    $("triggeredAlertBanner").classList.add("hidden");
  }
}

/* ==================== PRODUCT DETAIL MODAL (IMAGES + VIDEO) ==================== */
window.openProductDetail = (listingId) => {
  const it = shop.items.find((x) => x.listing_id === listingId);
  if (!it) return;

  $("detailBrandCat").textContent = `${it.brand} · ${it.category} · ${it.featured_section}`;
  $("detailTitle").textContent = it.name;

  const thumbs = [
    ...it.gallery_images.map(
      (img, idx) => `
      <button class="thumb-btn ${idx === 0 ? "active" : ""}" data-media-type="image" data-media-src="${esc(img)}" aria-label="View image ${idx + 1}">
        <img src="${esc(img)}" alt="Thumbnail ${idx + 1}" />
      </button>`
    ),
    ...(it.video_url
      ? [`<button class="thumb-btn" data-media-type="video" data-media-src="${esc(it.video_url)}" aria-label="Play product video">▶ Video</button>`]
      : []),
  ].join("");

  const highlightsHtml = (it.highlights || []).length
    ? `<ul class="highlights-list">${it.highlights.map((h) => `<li>${esc(h)}</li>`).join("")}</ul>`
    : "";

  $("productDetailBody").innerHTML = `
    <div>
      <div class="gallery-stage" id="detailMediaStage">
        <img src="${esc(it.image_url)}" alt="${esc(it.name)}" />
      </div>
      <div class="gallery-thumbs" id="detailGalleryThumbs">${thumbs}</div>
    </div>

    <div>
      <div class="price-row" style="margin-bottom:8px;">
        <span class="price-now mono" style="font-size:1.85rem;">${fmt(it.price)}</span>
        ${it.compare_at_price > it.price ? `<span class="price-was mono">${fmt(it.compare_at_price)}</span>` : ""}
        ${it.savings_pct >= 5 ? `<span class="m-badge m-badge-rose">Save ${fmt(it.savings_cad)} (${it.savings_pct}%)</span>` : ""}
      </div>
      <div class="muted-sm">⭐ ${it.rating.toFixed(1)} (${it.review_count} verified reviews) · SKU <span class="mono">${esc(it.sku)}</span></div>
      <p style="margin-top:12px;color:var(--text-secondary);font-size:0.92rem;">${esc(it.description)}</p>
      ${highlightsHtml}

      <div class="return-policy-card">
        <strong>↩️ ${esc(it.return_badge)}</strong>
        <p style="margin-top:4px;color:var(--text-secondary);">Prepaid Canadian return label included. Simple online return initiation from <em>Orders &amp; Returns</em> with fast refund processing.</p>
      </div>

      <div style="display:flex;align-items:center;gap:12px;margin-top:14px;flex-wrap:wrap;">
        <div class="qty-stepper">
          <button type="button" id="detailQtyMinus" aria-label="Decrease quantity">−</button>
          <span id="detailQtyVal">1</span>
          <button type="button" id="detailQtyPlus" aria-label="Increase quantity">+</button>
        </div>
        <button class="m-btn m-btn-primary" id="btnDetailAddCart">🛒 Add to Cart</button>
        <button class="m-btn m-btn-emerald" id="btnDetailBuyNow">⚡ Buy Now</button>
      </div>

      <div style="display:flex;gap:10px;margin-top:12px;flex-wrap:wrap;">
        <button class="m-btn m-btn-outline m-btn-sm" onclick="toggleWishlist(${it.listing_id})">❤️ Save to Wishlist</button>
        <button class="m-btn m-btn-outline m-btn-sm" onclick="openPriceAlertModal(${it.listing_id})">🔔 Alert Me on Price Drop</button>
      </div>
    </div>
  `;

  // Bind gallery image/video switcher
  $("detailGalleryThumbs").querySelectorAll(".thumb-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      $("detailGalleryThumbs").querySelectorAll(".thumb-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      const stage = $("detailMediaStage");
      if (btn.dataset.mediaType === "video") {
        stage.innerHTML = `<video src="${esc(btn.dataset.mediaSrc)}" controls autoplay muted playsinline></video>`;
      } else {
        stage.innerHTML = `<img src="${esc(btn.dataset.mediaSrc)}" alt="${esc(it.name)}" />`;
      }
    });
  });

  let qty = 1;
  $("detailQtyMinus").onclick = () => { qty = Math.max(1, qty - 1); $("detailQtyVal").textContent = String(qty); };
  $("detailQtyPlus").onclick = () => { qty = Math.min(20, qty + 1); $("detailQtyVal").textContent = String(qty); };
  $("btnDetailAddCart").onclick = async () => {
    await addToCart(it.listing_id, qty);
    $("productDetailModal").classList.add("hidden");
  };
  $("btnDetailBuyNow").onclick = async () => {
    await addToCart(it.listing_id, qty, false);
    $("productDetailModal").classList.add("hidden");
    openCheckoutModal();
  };

  $("productDetailModal").classList.remove("hidden");
};

/* ==================== CART (+ / - STEPPERS) ==================== */
window.addToCart = async (listingId, deltaQty = 1, openDrawer = true) => {
  const existing = (shop.cart.items || []).find((i) => i.listing_id === listingId);
  const newQty = (existing ? existing.quantity : 0) + deltaQty;
  try {
    shop.cart = await api("/api/storefront/cart", {
      method: "PUT",
      body: JSON.stringify({ session_id: shop.sessionId, listing_id: listingId, quantity: Math.max(0, newQty) }),
    });
    renderBadges();
    renderCartDrawer();
    toast(deltaQty > 0 ? "Added to cart!" : "Cart updated.");
    if (openDrawer) $("cartDrawerBackdrop").classList.remove("hidden");
  } catch (err) {
    toast(err.message, true);
  }
};

window.setCartQty = async (listingId, qty) => {
  try {
    shop.cart = await api("/api/storefront/cart", {
      method: "PUT",
      body: JSON.stringify({ session_id: shop.sessionId, listing_id: listingId, quantity: Math.max(0, qty) }),
    });
    renderBadges();
    renderCartDrawer();
  } catch (err) {
    toast(err.message, true);
  }
};

function renderCartDrawer() {
  const c = shop.cart;
  $("cartSubMeta").textContent = `${c.total_quantity} item(s)`;
  $("cartSubtotal").textContent = fmt(c.subtotal);
  $("cartShipping").textContent = c.shipping_fee === 0 && c.subtotal > 0 ? "FREE" : fmt(c.shipping_fee);
  $("btnProceedCheckout").disabled = !c.items.length;

  const pct = Math.min(100, c.free_shipping_threshold > 0 ? (c.subtotal / c.free_shipping_threshold) * 100 : 100);
  $("freeShipProgressBox").innerHTML = c.amount_to_free_shipping <= 0 && c.subtotal > 0
    ? `<strong class="text-emerald">🎉 You unlocked FREE Canadian shipping!</strong><div class="progress-track"><div class="progress-fill" style="width:100%"></div></div>`
    : `Add <strong class="mono">${fmt(c.amount_to_free_shipping)}</strong> more for <strong>FREE shipping</strong><div class="progress-track"><div class="progress-fill" style="width:${pct}%"></div></div>`;

  if (!c.items.length) {
    $("cartItemsContainer").innerHTML = `<div class="empty-box">Your shopping cart is empty. Browse deals to add items!</div>`;
    return;
  }

  $("cartItemsContainer").innerHTML = c.items
    .map(
      (item) => `
      <div class="cart-item">
        <img src="${esc(item.image_url)}" alt="${esc(item.name)}" />
        <div>
          <div style="font-weight:700;font-size:0.86rem;line-height:1.3;">${esc(item.name)}</div>
          <div class="muted-sm mono" style="margin:3px 0;">${fmt(item.unit_price)} each</div>
          <div style="display:flex;justify-content:space-between;align-items:center;margin-top:6px;">
            <div class="qty-stepper">
              <button onclick="setCartQty(${item.listing_id}, ${item.quantity - 1})" aria-label="Decrease">−</button>
              <span>${item.quantity}</span>
              <button onclick="setCartQty(${item.listing_id}, ${item.quantity + 1})" aria-label="Increase">+</button>
            </div>
            <strong class="mono">${fmt(item.line_total)}</strong>
            <button class="m-btn m-btn-danger m-btn-sm" onclick="setCartQty(${item.listing_id}, 0)" aria-label="Remove">✕</button>
          </div>
        </div>
      </div>`
    )
    .join("");
}

/* ==================== WISHLIST ==================== */
window.toggleWishlist = async (listingId) => {
  try {
    const res = await api("/api/storefront/wishlist/toggle", {
      method: "POST",
      body: JSON.stringify({ session_id: shop.sessionId, listing_id: listingId }),
    });
    shop.wishlist = res.items;
    renderBadges();
    renderProductGrid();
    renderWishlistDrawer();
    toast(res.saved ? "Saved to your Wishlist ❤️" : "Removed from Wishlist.");
  } catch (err) {
    toast(err.message, true);
  }
};

function renderWishlistDrawer() {
  if (!shop.wishlist.length) {
    $("wishlistContainer").innerHTML = `<div class="empty-box">No saved items yet. Tap ❤️ on any product to bookmark it.</div>`;
    return;
  }
  $("wishlistContainer").innerHTML = shop.wishlist
    .map(
      (w) => `
      <div class="cart-item">
        <img src="${esc(w.image_url)}" alt="${esc(w.name)}" />
        <div>
          <div style="font-weight:700;font-size:0.86rem;">${esc(w.name)}</div>
          <div class="mono" style="font-weight:800;margin:4px 0;">${fmt(w.price)}</div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:6px;">
            <button class="m-btn m-btn-primary m-btn-sm" onclick="addToCart(${w.listing_id}, 1)">Move to Cart</button>
            <button class="m-btn m-btn-outline m-btn-sm" onclick="openPriceAlertModal(${w.listing_id})">🔔 Alert</button>
            <button class="m-btn m-btn-danger m-btn-sm" onclick="toggleWishlist(${w.listing_id})">Remove</button>
          </div>
        </div>
      </div>`
    )
    .join("");
}

/* ==================== PRICE DROP ALERTS ==================== */
window.openPriceAlertModal = (listingId) => {
  const it = shop.items.find((x) => x.listing_id === listingId) || shop.wishlist.find((x) => x.listing_id === listingId);
  if (!it) return;
  $("alertListingId").value = String(listingId);
  $("alertModalProduct").textContent = `${it.name} (Current price: ${fmt(it.price)})`;
  $("alertTargetPrice").value = (Math.max(1, it.price * 0.92)).toFixed(2);
  $("alertEmail").value = $("chkEmail").value || "shopper@example.ca";
  $("priceAlertModal").classList.remove("hidden");
};

window.deletePriceAlert = async (alertId) => {
  try {
    await api(`/api/storefront/alerts/${alertId}`, { method: "DELETE" });
    toast("Price alert removed.");
    await refreshStorefront();
  } catch (err) {
    toast(err.message, true);
  }
};

function renderAlertsDrawer() {
  if (!shop.alerts.length) {
    $("alertsContainer").innerHTML = `<div class="empty-box">No active price reminders yet. Click 🔔 on any product to watch for a price drop!</div>`;
    return;
  }
  $("alertsContainer").innerHTML = shop.alerts
    .map(
      (a) => `
      <div class="order-card">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
          <span class="m-badge ${a.status === "TRIGGERED" ? "m-badge-emerald" : "m-badge-amber"}">${esc(a.status)}</span>
          <button class="m-btn m-btn-danger m-btn-sm" onclick="deletePriceAlert(${a.id})">Delete</button>
        </div>
        <div style="font-weight:700;margin-top:6px;font-size:0.88rem;">${esc(a.product_name)}</div>
        <div class="muted-sm mono" style="margin-top:4px;">
          Target: ≤ ${fmt(a.target_price)} · Now: <strong>${fmt(a.current_price)}</strong>
        </div>
        <div class="muted-sm" style="margin-top:2px;">Notify: ${esc(a.customer_email)}</div>
        ${a.status === "TRIGGERED" ? `<button class="m-btn m-btn-emerald m-btn-sm" style="margin-top:8px;" onclick="addToCart(${a.listing_id}, 1)">🛒 Buy Now at ${fmt(a.current_price)}</button>` : ""}
      </div>`
    )
    .join("");
}

/* ==================== MULTI-STEP CHECKOUT ==================== */
function setCheckoutStep(stepNum) {
  shop.checkoutStep = stepNum;
  document.querySelectorAll("#checkoutStepper .step").forEach((el) => {
    const n = Number(el.dataset.step);
    el.classList.toggle("active", n === stepNum);
    el.classList.toggle("done", n < stepNum);
  });
  document.querySelectorAll(".checkout-step").forEach((el) => {
    el.classList.toggle("active", Number(el.dataset.stepPanel) === stepNum);
  });
  if (stepNum === 3) renderCheckoutReview();
}

function openCheckoutModal() {
  if (!shop.cart.items.length) {
    toast("Your cart is empty!", true);
    return;
  }
  $("cartDrawerBackdrop").classList.add("hidden");
  setCheckoutStep(1);
  $("checkoutModal").classList.remove("hidden");
}

function renderCheckoutReview() {
  const c = shop.cart;
  const prov = $("chkProvince").value;
  const taxRate = shop.taxRates[prov] ?? 0.13;
  const promo = $("chkPromo").value.trim().toUpperCase();
  const discount = promo === "SMART5" ? Number((c.subtotal * 0.05).toFixed(2)) : 0;
  const taxable = Math.max(0, c.subtotal - discount);
  const tax = Number((taxable * taxRate).toFixed(2));
  const total = Number((taxable + c.shipping_fee + tax).toFixed(2));
  const last4 = ($("chkCardNumber").value.replace(/\D/g, "").slice(-4) || "4242");

  $("checkoutReviewBox").innerHTML = `
    <div class="order-card" style="margin-bottom:12px;">
      <div style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:10px;font-size:0.86rem;">
        <div><strong>Ship To:</strong> ${esc($("chkName").value)}, ${esc($("chkStreet").value)}, ${esc($("chkCity").value)}, ${esc(prov)} ${esc($("chkPostal").value)}</div>
        <div><strong>Payment:</strong> ${esc($("chkCardBrand").value)} •••• ${esc(last4)}</div>
      </div>
    </div>
    <div style="display:flex;flex-direction:column;gap:8px;margin-bottom:14px;">
      ${c.items.map((i) => `<div class="summary-line"><span>${i.quantity}x ${esc(i.name)}</span><strong class="mono">${fmt(i.line_total)}</strong></div>`).join("")}
    </div>
    <div class="order-card">
      <div class="summary-line"><span>Items Subtotal</span><span class="mono">${fmt(c.subtotal)}</span></div>
      ${discount > 0 ? `<div class="summary-line text-emerald"><span>Promo SMART5 (5% off)</span><span class="mono">-${fmt(discount)}</span></div>` : ""}
      <div class="summary-line"><span>Shipping</span><span class="mono">${c.shipping_fee === 0 ? "FREE" : fmt(c.shipping_fee)}</span></div>
      <div class="summary-line"><span>Estimated Tax (${(taxRate * 100).toFixed(2)}% ${esc(prov)})</span><span class="mono">${fmt(tax)}</span></div>
      <div class="summary-line" style="margin-top:8px;padding-top:8px;border-top:1px solid var(--border);font-size:1.08rem;">
        <strong>Order Total (CAD)</strong><strong class="mono text-emerald">${fmt(total)}</strong>
      </div>
    </div>
  `;
}

/* ==================== CUSTOMER ORDERS & EASY RETURNS ==================== */
async function loadCustomerOrders() {
  const email = $("lookupOrderEmail").value.trim();
  const q = email ? `?email=${encodeURIComponent(email)}` : "";
  try {
    const orders = await api(`/api/storefront/orders${q}`);
    if (!orders.length) {
      $("customerOrdersList").innerHTML = `<div class="empty-box">No matching orders found.</div>`;
      return;
    }

    $("customerOrdersList").innerHTML = orders
      .map((o) => {
        const pol = o.return_policy;
        const rma = o.existing_return;
        return `
          <div class="order-card">
            <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
              <div>
                <strong class="mono">${esc(o.order_number)}</strong>
                <span class="muted-sm"> · ${esc(o.customer_name)} (${esc(o.customer_email)})</span>
              </div>
              <span class="m-badge ${o.status === "DELIVERED" || o.status === "CUSTOMER_CONFIRMED" ? "m-badge-emerald" : "m-badge-amber"}">${esc(o.status)}</span>
            </div>
            <div style="margin-top:6px;font-weight:600;">${o.quantity}x ${esc(o.product_name)} — <span class="mono">${fmt(o.customer_total_paid)}</span></div>
            <div class="muted-sm" style="margin-top:4px;">
              🚚 ${esc(o.carrier || "Carrier Assigned")} · Tracking: <span class="mono">${esc(o.tracking_number || "Pending")}</span> ·
              ↩️ Easy ${pol.customer_return_window_days}-day return until <span class="mono">${pol.customer_return_deadline.slice(0, 10)}</span> (${pol.customer_days_left}d left)
            </div>
            <div style="margin-top:10px;display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
              ${rma
                ? `<span class="m-badge m-badge-amber">Return ${esc(rma.rma_number)}: ${esc(rma.status)} · Prepaid Label: ${esc(rma.return_label_code)}</span>`
                : pol.eligible_for_return && o.status !== "CANCELLED"
                  ? `<button class="m-btn m-btn-outline m-btn-sm" onclick="requestCustomerReturn(${o.id}, '${esc(o.customer_email)}')">↩️ Start Easy Return (${pol.customer_days_left}d left)</button>`
                  : `<span class="muted-sm">Return window closed</span>`}
            </div>
          </div>`;
      })
      .join("");
  } catch (err) {
    toast(err.message, true);
  }
}

window.requestCustomerReturn = async (orderId, email) => {
  const reason = prompt("Reason for return (e.g., Changed mind, Wrong size, Arrived damaged):", "Changed mind / no longer needed");
  if (!reason) return;
  try {
    const rma = await api("/api/returns", {
      method: "POST",
      body: JSON.stringify({ order_id: orderId, customer_email: email, reason }),
    });
    toast(`Return ${rma.rma_number} created! Prepaid label: ${rma.return_label_code}`);
    await loadCustomerOrders();
  } catch (err) {
    toast(err.message, true);
  }
};

/* ==================== EVENTS ==================== */
function bindEvents() {
  document.querySelectorAll(".seg-btn").forEach((b) => b.addEventListener("click", () => setTheme(b.dataset.themeChoice)));

  let searchTimer = null;
  $("shopSearchInput").addEventListener("input", (e) => {
    shop.search = e.target.value;
    $("btnClearSearch").classList.toggle("hidden", !shop.search);
    clearTimeout(searchTimer);
    searchTimer = setTimeout(refreshStorefront, 200);
  });
  $("btnClearSearch").addEventListener("click", () => {
    $("shopSearchInput").value = "";
    shop.search = "";
    $("btnClearSearch").classList.add("hidden");
    refreshStorefront();
  });

  $("shopSortSelect").addEventListener("change", (e) => {
    shop.sort = e.target.value;
    refreshStorefront();
  });

  $("btnHeroBrowseDeals").addEventListener("click", () => {
    shop.selectedSection = "Featured Deals";
    refreshStorefront();
    $("shopProductGrid").scrollIntoView({ behavior: "smooth" });
  });
  $("btnHeroTrackReturn").addEventListener("click", () => {
    $("ordersModal").classList.remove("hidden");
    loadCustomerOrders();
  });

  $("btnOpenCart").addEventListener("click", () => $("cartDrawerBackdrop").classList.remove("hidden"));
  $("btnOpenWishlist").addEventListener("click", () => $("wishlistDrawerBackdrop").classList.remove("hidden"));
  $("btnOpenAlerts").addEventListener("click", () => $("alertsDrawerBackdrop").classList.remove("hidden"));
  $("btnViewTriggeredAlerts").addEventListener("click", () => $("alertsDrawerBackdrop").classList.remove("hidden"));
  $("btnOpenOrders").addEventListener("click", () => {
    $("ordersModal").classList.remove("hidden");
    loadCustomerOrders();
  });
  $("btnLookupOrders").addEventListener("click", loadCustomerOrders);

  // Close drawers & modals on button, backdrop click, or Escape key
  document.querySelectorAll("[data-close]").forEach((btn) => {
    btn.addEventListener("click", () => $(btn.dataset.close).classList.add("hidden"));
  });
  ["cartDrawerBackdrop", "wishlistDrawerBackdrop", "alertsDrawerBackdrop", "productDetailModal", "priceAlertModal", "checkoutModal", "ordersModal"].forEach((id) => {
    $(id).addEventListener("click", (e) => { if (e.target.id === id) $(id).classList.add("hidden"); });
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      ["cartDrawerBackdrop", "wishlistDrawerBackdrop", "alertsDrawerBackdrop", "productDetailModal", "priceAlertModal", "checkoutModal", "ordersModal"].forEach((id) => $(id).classList.add("hidden"));
    }
  });

  // Price alert submit
  $("priceAlertForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const created = await api("/api/storefront/alerts", {
        method: "POST",
        body: JSON.stringify({
          session_id: shop.sessionId,
          listing_id: Number($("alertListingId").value),
          target_price: Number($("alertTargetPrice").value),
          customer_email: $("alertEmail").value.trim(),
        }),
      });
      $("priceAlertModal").classList.add("hidden");
      toast(created.status === "TRIGGERED" ? "🔔 Price is ALREADY at or below your target!" : `🔔 Alert set for ≤ ${fmt(created.target_price)}!`);
      await refreshStorefront();
    } catch (err) {
      toast(err.message, true);
    }
  });

  // Checkout navigation
  $("btnProceedCheckout").addEventListener("click", openCheckoutModal);
  $("btnStep1Next").addEventListener("click", () => setCheckoutStep(2));
  $("btnStep2Back").addEventListener("click", () => setCheckoutStep(1));
  $("btnStep2Next").addEventListener("click", () => setCheckoutStep(3));
  $("btnStep3Back").addEventListener("click", () => setCheckoutStep(2));

  $("storeCheckoutForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = $("btnPlaceFinalOrder");
    btn.disabled = true;
    btn.textContent = "⏳ Verifying Stock & Placing Order...";
    try {
      const last4 = ($("chkCardNumber").value.replace(/\D/g, "").slice(-4) || "4242").padStart(4, "4");
      const receipt = await api("/api/storefront/checkout", {
        method: "POST",
        body: JSON.stringify({
          session_id: shop.sessionId,
          customer_name: $("chkName").value.trim(),
          customer_email: $("chkEmail").value.trim(),
          customer_phone: $("chkPhone").value.trim(),
          shipping_street: $("chkStreet").value.trim(),
          shipping_city: $("chkCity").value.trim(),
          shipping_province: $("chkProvince").value,
          shipping_postal_code: $("chkPostal").value.trim(),
          card_brand: $("chkCardBrand").value,
          card_last4: last4,
          promo_code: $("chkPromo").value.trim(),
        }),
      });

      $("checkoutReceiptBox").innerHTML = `
        <div class="return-policy-card" style="margin-top:0;">
          <h3 style="margin-bottom:4px;">🎉 Order Confirmed — Receipt ${esc(receipt.checkout_id)}</h3>
          <p>Paid <strong>${fmt(receipt.grand_total)}</strong> (${esc(receipt.payment_method_label)}). Confirmation emailed to <strong>${esc(receipt.customer_email)}</strong>.</p>
        </div>
        <div style="display:flex;flex-direction:column;gap:10px;margin-top:12px;">
          ${receipt.orders.map((o) => `
            <div class="order-card">
              <div style="display:flex;justify-content:space-between;">
                <strong class="mono">${esc(o.order_number)}</strong>
                <span class="m-badge m-badge-emerald">${esc(o.status)}</span>
              </div>
              <div style="margin-top:4px;">${o.quantity}x ${esc(o.product_name)} (${fmt(o.customer_total_paid)})</div>
              <div class="muted-sm" style="margin-top:4px;">
                🚚 ${esc(o.carrier || "Carrier")} · Tracking: <span class="mono">${esc(o.tracking_number || "Processing")}</span> ·
                ↩️ Easy ${o.customer_return_window_days}-day return until <span class="mono">${(o.customer_return_deadline || "").slice(0, 10)}</span>
              </div>
            </div>`).join("")}
        </div>
        <div class="step-actions">
          <button type="button" class="m-btn m-btn-primary" onclick="document.getElementById('checkoutModal').classList.add('hidden')">Continue Shopping</button>
        </div>
      `;
      setCheckoutStep(4);
      $("lookupOrderEmail").value = receipt.customer_email;
      await refreshStorefront();
    } catch (err) {
      toast(err.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = "🔒 Place Order & Pay Now";
    }
  });
}

document.addEventListener("DOMContentLoaded", () => {
  setTheme(localStorage.getItem("smartshopping_shop_theme") || "white");
  bindEvents();
  refreshStorefront();
});
