def normalize_allergen(value: str) -> str:
    return value.strip().lower().replace(" ", "_")


def find_allergen_conflicts(
    dish_allergens: list[str],
    user_allergens: list[str],
) -> list[str]:
    dish_set = {
        normalize_allergen(allergen)
        for allergen in dish_allergens
    }

    user_set = {
        normalize_allergen(allergen)
        for allergen in user_allergens
    }

    return sorted(dish_set.intersection(user_set))


def has_allergen_conflict(
    dish_allergens: list[str],
    user_allergens: list[str],
) -> bool:
    return bool(
        find_allergen_conflicts(
            dish_allergens=dish_allergens,
            user_allergens=user_allergens,
        )
    )