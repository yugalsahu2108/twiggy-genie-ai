import json
import asyncio
from contextlib import suppress
import re
from uuid import UUID
from collections.abc import AsyncIterator
from difflib import SequenceMatcher

from fastapi import APIRouter, Depends, HTTPException
from app.modules.cart.schemas import AddCartItemRequest, UpdateCartItemRequest
from app.modules.cart.service import add_item_to_cart, remove_cart_item, update_cart_item, view_user_cart
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_app_user
from app.db.database import get_db
from app.mcp_server.server import add_to_cart_tool, get_menu_tool, search_restaurants_tool
from app.modules.genie.ai import correct_food_spelling, interpret_action, interpret_prompt
from app.modules.genie.schemas import GenieAddToCartRequest, GenieAgentRequest, GenieAgentResponse, GenieFeaturedDish, GenieRestaurantResult, GenieSearchRequest, GenieSearchResponse
from app.modules.confirmation.service import confirm_high_value_order, preview_user_order
from app.modules.orders.repository import get_orders_for_user
from app.modules.orders.schemas import CancelOrderRequest, PlaceOrderRequest
from app.modules.orders.service import cancel_user_order, place_user_order, track_user_order
from app.modules.restaurants.models import Restaurant
from app.modules.users.models import Profile


router = APIRouter(prefix="/api/genie", tags=["Genie"])


def _sse(event: str, payload: object) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _conversation_reply(prompt: str) -> str | None:
    text = re.sub(r"[^a-z ]", " ", prompt.lower()).strip()
    text = re.sub(r"\s+", " ", text)
    greetings = {"hi", "hello", "hey", "gm", "good morning", "morning", "good afternoon", "good evening", "sup", "whats up", "what s up"}
    if text in greetings:
        return "Hi! I’m Genie. Tell me what you’d like to eat, your budget, or your preferred city."
    if text in {"thanks", "thank you", "ok", "okay", "cool", "great"}:
        return "You’re welcome. What would you like to order?"
    if text in {"help", "what can you do", "what do you do", "how are you", "who are you"}:
        return "I can find dishes, apply your diet and budget preferences, add items to your cart, preview checkout, and track orders. What are you craving?"
    return None


def _dish_similarity(query: str, name: str) -> float:
    query = re.sub(r"[^a-z0-9 ]", " ", query.lower()).strip()
    name = re.sub(r"[^a-z0-9 ]", " ", name.lower()).strip()
    if not query:
        return 0
    if query in name:
        return 1
    query_words = query.split()
    name_words = name.split()
    scores = [max(SequenceMatcher(None, word, candidate).ratio() for candidate in name_words) for word in query_words]
    return min(scores, default=0)


@router.post("/search", response_model=GenieSearchResponse)
async def genie_search(payload: GenieSearchRequest, db: AsyncSession = Depends(get_db)) -> GenieSearchResponse:
    return await _search(payload, db)


async def _search(payload, db, emit=None):
    conversation_reply = _conversation_reply(payload.prompt)
    if conversation_reply:
        return GenieSearchResponse(reply=conversation_reply, filters={}, trace=["Preparing a conversational reply"], restaurants=[])

    corrections: list[str] = []
    prompt = correct_food_spelling(payload.prompt, corrections)
    intent = await interpret_prompt(prompt, payload.context, emit)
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
    if emit:
        emit("Searching restaurant menus")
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
    async def collect(restaurants: list[dict], fuzzy: bool = False) -> list[GenieRestaurantResult]:
        found: list[GenieRestaurantResult] = []
        for restaurant in restaurants:
            menu = await get_menu_tool(db, restaurant["id"])
            eligible = menu.get("dishes", [])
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
                threshold = 0.58 if fuzzy else 1
                eligible = [dish for dish in eligible if _dish_similarity(query, dish.get("name", "")) >= threshold]
            featured = max(eligible, key=lambda dish: (dish.get("rating") or 0, -(dish.get("price") or 0)), default=None)
            if featured is None:
                continue
            found.append(GenieRestaurantResult(
                **restaurant,
                featured_dish=GenieFeaturedDish(id=featured["id"], name=featured["name"], price=featured["price"]),
            ))
        return found[:6]

    recommendations = await collect(raw_result["restaurants"])
    if not recommendations and query:
        if emit:
            emit("Trying menu-wide fuzzy matching")
        broad_result = await search_restaurants_tool(
            db, q=None, city=filters.get("city"), cuisine=filters.get("cuisine"), diet=filters.get("diet"),
            max_price=filters.get("max_price"), max_eta=filters.get("max_eta"), min_rating=filters.get("min_rating"),
            latitude=payload.latitude, longitude=payload.longitude, limit=20,
        )
        recommendations = await collect(broad_result["restaurants"], fuzzy=True)
    if recommendations:
        reply = f"I found {len(recommendations)} places that fit your request."
    else:
        reply = "I could not find an exact match. Try a wider budget, city, or cuisine."
    if corrections:
        reply = f"I read {', '.join(corrections)}. {reply}"
    trace.append("Checking matching dishes")
    trace.append("Preparing recommendations")
    return GenieSearchResponse(reply=reply, filters=filters, trace=trace, restaurants=recommendations)


@router.post("/search/stream")
async def genie_search_stream(payload: GenieSearchRequest, db: AsyncSession = Depends(get_db)) -> StreamingResponse:
    """Stream safe, user-facing progress events and the final structured response."""
    async def events() -> AsyncIterator[str]:
        yield _sse("trace", {"message": "Understanding your request"})
        queue = asyncio.Queue()
        task = asyncio.create_task(_search(payload, db, queue.put_nowait))
        task.add_done_callback(lambda _: queue.put_nowait(None))
        try:
            while (message := await queue.get()) is not None:
                yield _sse("trace", {"message": message})
            response = await task
        except Exception:
            yield _sse("error", {"message": "Genie is unavailable right now."})
            return
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await task
        for step in response.trace[2:]:
            yield _sse("trace", {"message": step})
        yield _sse("complete", response.model_dump(mode="json"))

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


@router.post("/cart")
async def genie_add_to_cart(
    payload: GenieAddToCartRequest,
    user=Depends(get_current_app_user),
    db: AsyncSession = Depends(get_db),
):
    """Add Genie’s selected recommendation through the shared MCP cart tool."""
    return await add_to_cart_tool(db, user.id, payload.dish_id, payload.quantity)


@router.post("/agent", response_model=GenieAgentResponse)
async def genie_agent(
    payload: GenieAgentRequest,
    user=Depends(get_current_app_user),
    db: AsyncSession = Depends(get_db),
    emit=None,
) -> GenieAgentResponse:
    """Interpret and execute one complete Genie action on the server."""
    action = await interpret_action(payload.prompt, payload.context)
    state = dict(payload.state)
    trace = ["Understanding your request", "Selecting a Twiggy action"]
    if emit:
        emit(f"Action selected: {action.action.replace('_', ' ')}")

    if action.action == "search":
        if emit:
            emit("Searching restaurants with MCP")
        result = await _search(payload, db)
        return GenieAgentResponse(reply=result.reply, action="search", trace=result.trace, filters=result.filters, restaurants=result.restaurants, state=state)
    if action.action == "conversation":
        reply = _conversation_reply(payload.prompt) or "Tell me a dish, cuisine, city, budget, or delivery preference and I’ll help you find it."
        return GenieAgentResponse(reply=reply, action="conversation", trace=["Preparing a conversational reply"], state=state)

    if action.action == "add_to_cart":
        if emit:
            emit("Updating your cart")
        choices = payload.recommendations
        if action.selection == "highest_rating":
            choices = sorted(choices, key=lambda item: item.rating, reverse=True)
        elif action.rating is not None:
            choices = sorted(choices, key=lambda item: abs(item.rating - action.rating))
        elif action.selection == "named" and action.dish_name:
            choices = [item for item in choices if action.dish_name.lower() in item.name.lower()]
        if not choices:
            return GenieAgentResponse(reply="I could not identify a recommendation to add. Tell me the dish name or ask for the highest-rated one.", action="add_to_cart", trace=trace, state=state)
        selected = choices[0]
        if action.clear_before:
            current_cart = await view_user_cart(db, user.id)
            for item in list(current_cart.items):
                await remove_cart_item(db, user.id, item.dish_id, commit=False)
        await add_to_cart_tool(db, user.id, selected.id, 1)
        prefix = "Emptied your cart and added " if action.clear_before else "Added "
        return GenieAgentResponse(reply=f"{prefix}{selected.name} to your cart.", action="add_to_cart", trace=trace + ["Updating your cart"], state={**state, "last_dish": selected.id})

    if action.action in {"remove_from_cart", "clear_cart"}:
        if emit:
            emit("Updating your cart")
        cart = await view_user_cart(db, user.id)
        items = list(cart.items) if action.action == "clear_cart" else [item for item in cart.items if action.dish_name and action.dish_name.lower() in item.dish_name.lower()]
        if action.action == "remove_from_cart" and len(items) != 1:
            return GenieAgentResponse(reply="Tell me the full name of the cart dish you want to remove.", action=action.action, trace=trace, state=state)
        if not items:
            return GenieAgentResponse(reply="Your cart is already empty.", action=action.action, trace=trace, state=state)
        for item in items:
            await remove_cart_item(db, user.id, item.dish_id, commit=False)
        await db.commit()
        return GenieAgentResponse(reply="Emptied your cart." if action.action == "clear_cart" else f"Removed {items[0].dish_name} from your cart.", action=action.action, trace=trace + ["Updating your cart"], state=state)

    if action.action == "change_quantity":
        if emit:
            emit("Updating your cart quantity")
        cart = await view_user_cart(db, user.id)
        lines = [item for item in cart.items if not action.dish_name or action.dish_name.lower() in item.dish_name.lower()]
        if len(lines) != 1 or action.quantity is None:
            return GenieAgentResponse(reply="Tell me the full name of the cart dish and the quantity you want.", action="change_quantity", trace=trace, state=state)
        await update_cart_item(db, user.id, lines[0].dish_id, UpdateCartItemRequest(quantity=action.quantity))
        return GenieAgentResponse(reply=f"Your cart now has {action.quantity} × {lines[0].dish_name}.", action="change_quantity", trace=trace, state={**state, "last_dish": lines[0].dish_id})

    if action.action == "preview_order":
        if emit:
            emit("Preparing the cart preview")
        profile = await db.get(Profile, user.id)
        if profile is None or not profile.city or not profile.address:
            return GenieAgentResponse(reply="Please save your delivery city and address in Profile before checkout.", action="preview_order", trace=trace, state=state)
        preview = await preview_user_order(db, user.id)
        next_state = {**state, "confirmation_id": str(preview.confirmation_id), "high_value": str(preview.requires_second_confirmation).lower()}
        summary = ", ".join(f"{item.quantity} × {item.dish_name} ₹{item.line_total}" for item in preview.items)
        return GenieAgentResponse(reply=f"{summary}. Tax ₹{preview.tax_amount}, delivery ₹{preview.delivery_fee}, total ₹{preview.total_amount}. Reply yes to place the order.", action="preview_order", trace=trace + ["Preparing the cart preview"], state=next_state)

    if action.action == "confirm_order":
        if emit:
            emit("Validating your confirmation")
        if state.get("cancel_order_id"):
            cancelled = await cancel_user_order(db, user.id, UUID(state["cancel_order_id"]), CancelOrderRequest(reason="Cancelled in Genie"))
            return GenieAgentResponse(reply=f"Order #{str(cancelled.id)[:8]} cancelled.", action="cancel_order", trace=trace, state={})
        confirmation_id = state.get("confirmation_id")
        if not confirmation_id:
            return GenieAgentResponse(reply="Ask me to preview your cart before placing an order.", action="confirm_order", trace=trace, state=state)
        if state.get("high_value") == "true" and not state.get("second_confirmation_id"):
            second = await confirm_high_value_order(db, user.id, UUID(confirmation_id))
            return GenieAgentResponse(reply="This order is above ₹2,000. Reply yes again to approve the total and place it.", action="confirm_order", trace=trace, state={**state, "second_confirmation_id": str(second.second_confirmation_id)})
        order = await place_user_order(db, user.id, PlaceOrderRequest(confirmation_id=UUID(confirmation_id), second_confirmation_id=UUID(state["second_confirmation_id"]) if state.get("second_confirmation_id") else None))
        return GenieAgentResponse(reply=f"Order #{str(order.id)[:8]} placed. Estimated delivery in {order.eta_minutes} minutes.", action="confirm_order", trace=trace + ["Placing the confirmed order"], state={})

    if action.action == "swap_dish":
        if emit:
            emit("Finding a compatible replacement")
        cart = await view_user_cart(db, user.id)
        lines = [item for item in cart.items if action.dish_name and action.dish_name.lower() in item.dish_name.lower()]
        if len(lines) != 1 or not cart.restaurant_id:
            return GenieAgentResponse(reply="Tell me which cart dish you want to replace.", action="swap_dish", trace=trace, state=state)
        menu = await get_menu_tool(db, cart.restaurant_id)
        replacement = next((dish for dish in menu.get("dishes", []) if action.replacement.lower() in dish.get("name", "").lower()), None)
        if replacement is None and re.search(r"less spicy|milder", action.replacement.lower()):
            original = next((dish for dish in menu.get("dishes", []) if dish.get("id") == lines[0].dish_id), None)
            replacement = min((dish for dish in menu.get("dishes", []) if original and dish.get("spice_level", 99) < original.get("spice_level", 0)), key=lambda dish: dish.get("price", 0), default=None)
        if replacement is None:
            return GenieAgentResponse(reply="I could not find that replacement on the current restaurant menu.", action="swap_dish", trace=trace, state=state)
        await remove_cart_item(db, user.id, lines[0].dish_id, commit=False)
        await add_item_to_cart(db, user.id, AddCartItemRequest(dish_id=replacement["id"], quantity=lines[0].quantity))
        return GenieAgentResponse(reply=f"Swapped {lines[0].dish_name} for {replacement['name']}.", action="swap_dish", trace=trace, state={**state, "last_dish": replacement["id"]})

    orders = await get_orders_for_user(db, user.id)
    active = [order for order in orders if order.status not in {"DELIVERED", "CANCELLED"}]
    selected_order = next((order for order in orders if str(order.id).startswith(action.order_id)), None) if action.order_id else (active[0] if active else None)
    if action.action in {"track_order", "cancel_order"}:
        if emit:
            emit("Checking your order status")
        if selected_order is None:
            return GenieAgentResponse(reply="I could not find an active order for that request.", action=action.action, trace=trace, state=state)
        if action.action == "cancel_order":
            if state.get("cancel_order_id") != str(selected_order.id):
                return GenieAgentResponse(reply=f"Cancel order #{str(selected_order.id)[:8]}? Reply yes to confirm.", action="cancel_order", trace=trace, state={**state, "cancel_order_id": str(selected_order.id)})
            cancelled = await cancel_user_order(db, user.id, selected_order.id, CancelOrderRequest(reason="Cancelled in Genie"))
            return GenieAgentResponse(reply=f"Order #{str(cancelled.id)[:8]} cancelled.", action="cancel_order", trace=trace, state={})
        return GenieAgentResponse(reply=f"Order #{str(selected_order.id)[:8]} is {selected_order.status.replace('_', ' ').lower()}. Estimated delivery is {selected_order.eta_minutes} minutes.", action="track_order", trace=trace, state={**state, "tracked_order_id": str(selected_order.id)})

    if action.action == "order_history":
        completed = [order for order in orders if order.status != "CANCELLED"]
        if not orders:
            reply = "You do not have any orders yet."
        elif re.search(r"\b(?:what|which).*(?:ordered|bought|purchased)\b|\b(?:recent|latest|last)\s+orders?\b", payload.prompt.lower()):
            recent_items = []
            for order in orders[:5]:
                for item in order.items:
                    recent_items.append(f"{item.quantity} × {item.dish_name}")
            reply = "Recently, you ordered " + ", ".join(recent_items[:8]) + "."
        else:
            reply = f"You have {len(orders)} order{'s' if len(orders) != 1 else ''} in your history, including {len(completed)} active or completed order{'s' if len(completed) != 1 else ''}."
        return GenieAgentResponse(reply=reply, action="order_history", trace=trace + ["Counting your saved orders"], state=state)

    if action.action == "usual":
        restaurant_ids = {order.restaurant_id for order in orders if order.status != "CANCELLED"}
        restaurant_result = await db.execute(select(Restaurant).where(Restaurant.id.in_(restaurant_ids))) if restaurant_ids else None
        restaurant_names = {restaurant.id: restaurant.name for restaurant in restaurant_result.scalars().all()} if restaurant_result else {}
        counts: dict[str, int] = {}
        for order in orders:
            if order.status == "CANCELLED":
                continue
            restaurant_name = restaurant_names.get(order.restaurant_id, "")
            if action.restaurant_name and action.restaurant_name.lower() not in restaurant_name.lower():
                continue
            for item in order.items:
                key = f"{restaurant_name} · {item.dish_name}" if restaurant_name else item.dish_name
                counts[key] = counts.get(key, 0) + item.quantity
        usual = sorted(counts.items(), key=lambda item: item[1], reverse=True)[:3]
        if usual:
            scope = f" from {action.restaurant_name}" if action.restaurant_name else ""
            reply = "Your usual" + scope + " is " + ", ".join(f"{name} ({count})" for name, count in usual) + "."
        elif action.restaurant_name:
            reply = f"I could not find past orders from {action.restaurant_name}. Ask for your usual to see your saved order history."
        else:
            reply = "You do not have any completed order history yet."
        return GenieAgentResponse(reply=reply, action="usual", trace=trace, state=state)

    return GenieAgentResponse(reply="Tell me what you would like to do with your cart or order.", action=action.action, trace=trace, state=state)


@router.post("/agent/stream")
async def genie_agent_stream(
    payload: GenieAgentRequest,
    user=Depends(get_current_app_user),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    """Stream safe progress events followed by the complete agent response.

    The trace contains user-facing tool/action milestones only. Provider reasoning
    and credentials are never sent to the browser.
    """
    async def events() -> AsyncIterator[str]:
        yield _sse("trace", {"message": "Understanding your request"})
        yield _sse("trace", {"message": "Selecting a Twiggy action"})
        queue = asyncio.Queue()
        task = asyncio.create_task(genie_agent(payload, user, db, queue.put_nowait))
        task.add_done_callback(lambda _: queue.put_nowait(None))
        try:
            while (message := await queue.get()) is not None:
                yield _sse("trace", {"message": message})
            response = await task
        except Exception:
            yield _sse("error", {"message": "Genie is unavailable right now."})
            return
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await task
        for step in response.trace[2:]:
            yield _sse("trace", {"message": step})
        yield _sse("complete", response.model_dump(mode="json"))

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


@router.post("/swap/{source}/{target}")
async def swap_dish(source: str, target: str, user=Depends(get_current_app_user), db: AsyncSession = Depends(get_db)):
    cart = await view_user_cart(db, user.id)
    line = next((item for item in cart.items if item.dish_id == source), None)
    if not line or target == source:
        raise HTTPException(409, "Choose two different dishes and check your cart.")
    await remove_cart_item(db, user.id, source, commit=False)
    return await add_item_to_cart(db, user.id, AddCartItemRequest(dish_id=target, quantity=line.quantity))
