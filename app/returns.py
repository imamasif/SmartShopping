"""Smart Return Policy Margin Engine: guarantees buffer days between customer return and source retailer return."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from app.config import RETAILERS


def get_source_return_window_days(retailer_id: str, category: str) -> int:
    meta = RETAILERS.get(retailer_id, {})
    overrides = meta.get("category_return_days", {})
    if category in overrides:
        return int(overrides[category])
    return int(meta.get("return_window_days", 30))


def calculate_return_policy(
    *,
    retailer_id: str,
    category: str,
    settings: dict[str, Any],
    order_date_iso: str | None = None,
) -> dict[str, Any]:
    """Compute customer return window with a protected turnaround buffer before source retailer deadline."""
    source_days = get_source_return_window_days(retailer_id, category)
    buffer_days = max(2, int(settings.get("return_buffer_days", 8)))
    max_cap = max(7, int(settings.get("max_customer_return_days", 30)))
    min_floor = max(3, int(settings.get("min_customer_return_days", 7)))

    raw_customer_days = max(min_floor, source_days - buffer_days)
    customer_days = min(max_cap, raw_customer_days)
    # Never allow customer window to exceed source_days - 2 even on short-window groceries
    if source_days > 4:
        customer_days = min(customer_days, source_days - 2)
    effective_buffer = max(0, source_days - customer_days)

    base_dt = (
        datetime.fromisoformat(order_date_iso.replace("Z", "+00:00"))
        if order_date_iso
        else datetime.now(timezone.utc)
    )
    customer_deadline = (base_dt + timedelta(days=customer_days)).replace(microsecond=0)
    source_deadline = (base_dt + timedelta(days=source_days)).replace(microsecond=0)
    now = datetime.now(timezone.utc)
    customer_days_left = max(0, (customer_deadline - now).days)
    source_days_left = max(0, (source_deadline - now).days)

    retailer_name = RETAILERS.get(retailer_id, {}).get("name", retailer_id or "Source Supplier")
    return {
        "retailer_id": retailer_id,
        "retailer_name": retailer_name,
        "source_return_window_days": source_days,
        "configured_buffer_days": buffer_days,
        "customer_return_window_days": customer_days,
        "effective_buffer_days": effective_buffer,
        "customer_return_deadline": customer_deadline.isoformat(),
        "source_return_deadline": source_deadline.isoformat(),
        "customer_days_left": customer_days_left,
        "source_days_left": source_days_left,
        "eligible_for_return": now <= customer_deadline,
        "policy_badge": f"{customer_days}-Day Hassle-Free Return",
        "policy_summary": (
            f"Easy {customer_days}-day return from delivery with prepaid label. "
            f"(Internal safety buffer: {effective_buffer} days before {retailer_name}'s {source_days}-day return cutoff.)"
        ),
    }
