"""An explicit order limit includes every item, tax and delivery."""
import re

from fastapi import HTTPException

from app.utils.pricing import calculate_order_totals


_BUDGET = re.compile(
    r"\b(?:under|below|less than|within|up to|at most|no more than|max(?:imum)?|"
    r"budget(?: of| is)?|limit(?: of| is)?)\s*[:=]?\s*(?:₹|rs\.?|inr)?\s*"
    r"(\d(?:,?\d)*)\b(?!\.\d|\s*(?:min(?:ute)?s?|hours?|km|stars?|rating|items?|people)\b)",
    re.I,
)


def without_budget(prompt: str) -> str:
    """Keep price constraints out of dish and restaurant names."""
    return _BUDGET.sub(" ", prompt)


def stated_limit(prompt: str, previous: str = "") -> int | None:
    """Recognize monetary bounds independently of the language model."""
    match = _BUDGET.search(prompt)
    if match:
        value = int(match[1].replace(",", ""))
        if not 0 < value <= 2147483647:
            raise HTTPException(400, "Please enter a positive budget in rupees.")
        return value
    if re.fullmatch(r"[1-9]\d{0,9}", previous) and int(previous) <= 2147483647:
        return int(previous)
    return None


def enforce_total(total: int, limit: int | None) -> None:
    if limit is not None and total > limit:
        raise HTTPException(
            409,
            f"The total is ₹{total} including tax and delivery, above your ₹{limit} limit. "
            "Choose a cheaper dish or reduce the quantity.",
        )


def check_cart_budget(cart, max_total: int | None = None) -> None:
    """A later tool call cannot silently increase the cap on a nonempty cart."""
    if max_total is not None and (cart.max_total is None or max_total < cart.max_total):
        cart.max_total = max_total
        cart.version += 1
    if cart.max_total is not None:
        subtotal = sum(item.quantity * item.dish.price for item in cart.items)
        enforce_total(calculate_order_totals(subtotal).total, cart.max_total)
