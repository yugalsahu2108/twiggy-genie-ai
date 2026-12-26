import re

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_app_user
from app.db.database import get_db
from app.mcp_server.server import add_to_cart_tool, get_menu_tool, search_restaurants_tool
from app.modules.genie.schemas import GenieAddToCartRequest, GenieFeaturedDish, GenieRestaurantResult, GenieSearchRequest, GenieSearchResponse


router = APIRouter(prefix="/api/genie", tags=["Genie"])

CUISINES = ("south indian", "north indian", "street food", "seafood", "chinese", "healthy", "desserts", "biryani")
CITIES = ("bengaluru", "bangalore", "mumbai", "delhi", "hyderabad", "chennai", "pune")


def parse_prompt(prompt: str) -> tuple[dict[str, str | int], str]:
    text = prompt.strip().lower()
    filters: dict[str, str | int] = {}
    budget = re.search(r"(?:under|below|less than|within)\s*₹?\s*(\d+)", text)
    if budget:
        filters["max_price"] = int(budget.group(1))
    eta = re.search(r"(?:ready|delivery|in)\s*(?:under|within)?\s*(\d+)\s*(?:min|minute)", text)
    if eta:
        filters["max_eta"] = int(eta.group(1))
    if any(word in text for word in ("vegetarian", "veg", "vegan")):
        filters["diet"] = "veg"
    elif "jain" in text:
        filters["diet"] = "jain"
    elif "egg" in text:
        filters["diet"] = "eggetarian"
    elif any(word in text for word in ("chicken", "mutton", "non veg", "non-veg")):
        filters["diet"] = "nonveg"
    for cuisine in CUISINES:
        if cuisine in text:
            filters["cuisine"] = cuisine
            break
    for city in CITIES:
        if city in text:
            filters["city"] = "Bengaluru" if city == "bangalore" else city.title()
            break
    query = re.sub(r"(?:under|below|less than|within)\s*₹?\s*\d+", "", text)
    query = re.sub(r"(?:ready|delivery|in)\s*(?:under|within)?\s*\d+\s*(?:min|minute)s?", "", query)
    query = re.sub(r"\b(vegetarian|vegan|veg|jain|eggetarian|non\s*-?veg|chicken|mutton)\b", "", query)
    for term in (*CUISINES, *CITIES):
        query = query.replace(term, "")
    query = re.sub(
        r"\b(find|show|me|something|food|restaurant|restaurants|please|i|want|under|with|no|peanuts|dairy|in|near|around|for|and|or)\b",
        "",
        query,
    )
    return filters, " ".join(query.split())


@router.post("/search", response_model=GenieSearchResponse)
async def genie_search(payload: GenieSearchRequest, db: AsyncSession = Depends(get_db)) -> GenieSearchResponse:
    filters, query = parse_prompt(payload.prompt)
    raw_result = await search_restaurants_tool(
        db,
        q=query or None,
        city=filters.get("city"),
        cuisine=filters.get("cuisine"),
        diet=filters.get("diet"),
        max_price=filters.get("max_price"),
        max_eta=filters.get("max_eta"),
        latitude=payload.latitude,
        longitude=payload.longitude,
        limit=6,
    )
    recommendations = []
    for restaurant in raw_result["restaurants"]:
        menu = await get_menu_tool(db, restaurant["id"])
        dishes = menu.get("dishes", [])
        eligible = dishes
        requested_diet = filters.get("diet")
        if requested_diet == "veg":
            eligible = [dish for dish in eligible if dish.get("veg_type") == "veg"]
        elif requested_diet == "jain":
            eligible = [dish for dish in eligible if dish.get("jain_friendly") is True]
        elif requested_diet == "eggetarian":
            eligible = [dish for dish in eligible if dish.get("veg_type") in {"veg", "egg"}]
        elif requested_diet == "nonveg":
            eligible = [dish for dish in eligible if dish.get("veg_type") == "nonveg"]
        if isinstance(filters.get("max_price"), int):
            eligible = [dish for dish in eligible if dish.get("price", 0) <= filters["max_price"]]
        if query:
            matching = [dish for dish in eligible if query in dish.get("name", "").lower()]
            eligible = matching
        featured = max(eligible, key=lambda dish: (dish.get("rating") or 0, -(dish.get("price") or 0)), default=None)
        if featured is None:
            continue
        recommendations.append(GenieRestaurantResult(
            **restaurant,
            featured_dish=GenieFeaturedDish(id=featured["id"], name=featured["name"], price=featured["price"]) if featured else None,
        ))
    if recommendations:
        reply = f"I found {len(recommendations)} places that fit your request."
    else:
        reply = "I could not find an exact match. Try a wider budget, city, or cuisine."
    return GenieSearchResponse(reply=reply, filters=filters, restaurants=recommendations)


@router.post("/cart")
async def genie_add_to_cart(
    payload: GenieAddToCartRequest,
    user=Depends(get_current_app_user),
    db: AsyncSession = Depends(get_db),
):
    """Add Genie’s selected recommendation through the shared MCP cart tool."""
    return await add_to_cart_tool(db, user.id, payload.dish_id, payload.quantity)
