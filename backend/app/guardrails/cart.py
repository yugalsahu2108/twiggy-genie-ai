from collections.abc import Iterable

from app.guardrails.allergens import find_allergen_conflicts
from app.guardrails.diet import is_diet_compatible


def cart_guardrail_violations(items: Iterable, profile) -> list[str]:
    """Return deterministic safety violations for every dish in a cart.

    Cart writes already validate these rules. Rechecking at preview and order
    time protects against stale carts, direct database edits, and MCP clients
    that bypass the normal UI.
    """
    violations: list[str] = []
    for item in items:
        dish = item.dish
        if not is_diet_compatible(dish.veg_type, dish.jain_friendly, profile.diet):
            violations.append(f"{dish.name} does not match the saved diet")
        conflicts = find_allergen_conflicts(dish.allergens, profile.allergens)
        if conflicts:
            violations.append(f"{dish.name} contains saved allergens: {', '.join(conflicts)}")
    return violations
