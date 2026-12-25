def is_diet_compatible(
    dish_veg_type: str,
    dish_jain_friendly: bool,
    user_diet: str,
) -> bool:
    user_diet = user_diet.strip().lower()
    dish_veg_type = dish_veg_type.strip().lower()

    if user_diet in {"any", "none"}:
        return True

    if user_diet == "veg":
        return dish_veg_type == "veg"

    if user_diet == "jain":
        return (
            dish_veg_type == "veg"
            and dish_jain_friendly
        )

    if user_diet == "eggetarian":
        return dish_veg_type in {"veg", "egg"}

    if user_diet == "nonveg":
        return dish_veg_type in {"veg", "egg", "nonveg"}

    return False
