def requires_budget_confirmation(
    current_subtotal: int,
    additional_amount: int,
    user_budget: int,
) -> bool:
    """Require explicit checkout confirmation only for high-value carts.

    The profile budget is a recommendation/search preference. Blocking cart
    edits above that preference made it impossible to reach the mandatory
    confirmation flow for orders over ₹2,000.
    """
    new_total = current_subtotal + additional_amount

    return new_total > 2000
