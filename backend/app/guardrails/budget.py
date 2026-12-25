def requires_budget_confirmation(
    current_subtotal: int,
    additional_amount: int,
    user_budget: int,
) -> bool:
    new_total = current_subtotal + additional_amount

    return new_total > user_budget or new_total > 2000