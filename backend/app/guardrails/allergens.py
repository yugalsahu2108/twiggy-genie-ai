_ALIASES = {
    "peanuts": "peanut", "groundnut": "peanut", "groundnuts": "peanut",
    "tree_nuts": "tree_nut", "eggs": "egg", "milk": "dairy",
    "soya": "soy", "soybean": "soy", "soybeans": "soy",
}


def normalize_allergen(value: str) -> str:
    key = "_".join(value.lower().replace("-", " ").split())
    return _ALIASES.get(key, key)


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
    if user_set & {"nut", "nuts"}:
        user_set.update({"tree_nut", "peanut"})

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
