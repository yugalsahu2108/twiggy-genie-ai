from collections.abc import Iterable

from app.guardrails.allergens import find_allergen_conflicts
from app.guardrails.diet import is_diet_compatible


def cart_guardrail_violations(
    items: Iterable, profile, *, excluded: list[str] | None = None, diet: str | None = None,
) -> list[str]:
    """Return deterministic safety violations for every dish in a cart.

    Cart writes already validate these rules. Rechecking at preview and order
    time protects against stale carts, direct database edits, and MCP clients
    that bypass the normal UI.
    """
    violations: list[str] = []
    blocked = [*profile.allergens, *(excluded or [])]
    for item in items:
        dish = item.dish
        if any(rule and not is_diet_compatible(dish.veg_type, dish.jain_friendly, rule)
               for rule in (profile.diet, diet)):
            violations.append(f"{dish.name} does not match your diet")
        conflicts = find_allergen_conflicts(dish.allergens, blocked)
        if conflicts:
            violations.append(f"{dish.name} contains excluded allergens: {', '.join(conflicts)}")
    return violations
