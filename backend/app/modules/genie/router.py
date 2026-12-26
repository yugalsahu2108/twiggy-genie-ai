import re

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_app_user
from app.db.database import get_db
from app.mcp_server.server import add_to_cart_tool, get_menu_tool, search_restaurants_tool
from app.modules.genie.ai import interpret_prompt
from app.modules.genie.schemas import GenieAddToCartRequest, GenieFeaturedDish, GenieRestaurantResult, GenieSearchRequest, GenieSearchResponse


router = APIRouter(prefix="/api/genie", tags=["Genie"])


def _conversation_reply(prompt: str) -> str | None:
    text = re.sub(r"[^a-z ]", "", prompt.lower()).strip()
    if re.fullmatch(r"(?:hi|hello|hey|good morning|good afternoon|good evening)", text):
        return "Hi! I’m Genie. Tell me what you’d like to eat, your budget, or your preferred city."
    if text in {"thanks", "thank you", "ok", "okay"}:
        return "You’re welcome. What would you like to order?"
    return None


@router.post("/search", response_model=GenieSearchResponse)
async def genie_search(payload: GenieSearchRequest, db: AsyncSession = Depends(get_db)) -> GenieSearchResponse:
    conversation_reply = _conversation_reply(payload.prompt)
    if conversation_reply:
        return GenieSearchResponse(reply=conversation_reply, filters={}, trace=["Preparing a conversational reply"], restaurants=[])

    intent = await interpret_prompt(payload.prompt)
    filters = intent.model_dump(exclude_none=True, exclude={"query"})
    query = intent.query
    if not query and not filters:
        return GenieSearchResponse(
            reply="What would you like to eat? Tell me a dish, cuisine, city, diet, or budget.",
            filters={},
            trace=["Checking your request", "Waiting for a food preference"],
            restaurants=[],
        )
    trace = ["Understanding your request", "Searching restaurants with MCP"]
    if filters:
        trace.append("Applying your diet, budget, rating, and delivery preferences")
    raw_result = await search_restaurants_tool(
        db,
        q=query or None,
        city=filters.get("city"),
        cuisine=filters.get("cuisine"),
        diet=filters.get("diet"),
        max_price=filters.get("max_price"),
        max_eta=filters.get("max_eta"),
        min_rating=filters.get("min_rating"),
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
    trace.append("Checking matching dishes and allergens")
    trace.append("Preparing recommendations")
    return GenieSearchResponse(reply=reply, filters=filters, trace=trace, restaurants=recommendations)


@router.post("/cart")
async def genie_add_to_cart(
    payload: GenieAddToCartRequest,
    user=Depends(get_current_app_user),
    db: AsyncSession = Depends(get_db),
):
    """Add Genie’s selected recommendation through the shared MCP cart tool."""
    return await add_to_cart_tool(db, user.id, payload.dish_id, payload.quantity)
