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
from app.guardrails.allergens import find_allergen_conflicts
from app.guardrails.diet import is_diet_compatible
from app.db.database import get_db
from app.mcp_server.server import add_to_cart_tool, get_menu_tool, search_restaurants_tool
from app.modules.genie.ai import GenieAction, GenieIntent, ProviderTurn, correct_food_spelling, interpret_action, interpret_prompt, is_how_to
from app.modules.genie.language import MEALS, direct_action, meal_now, normalize_request, wants_suggestions
from app.modules.genie.selection import resolve_choice, selection_action
from app.modules.genie.schemas import GenieRecommendationInput
from app.modules.dishes.models import Dish
from app.modules.genie.schemas import GenieAddToCartRequest, GenieAgentRequest, GenieAgentResponse, GenieFeaturedDish, GenieRestaurantResult, GenieSearchRequest, GenieSearchResponse
from app.modules.confirmation.service import confirm_high_value_order, preview_user_order
from app.modules.orders.repository import get_orders_for_user
from app.modules.orders.schemas import CancelOrderRequest, PlaceOrderRequest
from app.modules.orders.service import cancel_user_order, place_user_order, track_user_order
from app.modules.restaurants.models import Restaurant
from app.modules.users.models import Profile


router = APIRouter(prefix="/api/genie", tags=["Genie"])
EXCLUSION = re.compile(
    r"\b(?:without|no|avoid|allergic to)\s+(peanuts?|tree[ _-]nuts?|soy|dairy|gluten|shellfish|eggs?)\b"
)


def _sse(event: str, payload: object) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _conversation_reply(prompt: str) -> str | None:
    """Local answers for common questions when no model is available."""
    text = re.sub(r"[^a-z ]", " ", prompt.lower()).strip()
    text = re.sub(r"\s+", " ", text)
    if is_how_to(text) and "cart" in text and re.search(r"\b(?:empty|clear|khali|khaali)\b", text):
        if re.search(r"\b(?:kaise|kaisey)\b", text):
            return "Cart kholo aur har dish ke neeche Remove dabao. Ya mujhe ‘cart khali karo’ likho."
        return "Open Cart and choose Remove for each item, or tell me “clear my cart”."
    if re.fullmatch(
        r"(?:(?:hi|hello|namaste|batao) )?(?:(?:a+p|tum|tu) (?:kaun|kon|koun)(?: ho| hai[n]?| he)?"
        r"|(?:a+pka|tumhara|tera) na+m kya (?:hai|he)|(?:kaun|kon|koun) (?:ho|hai) (?:a+p|tum))",
        text,
    ):
        return "Main Genie hoon, Twiggy ka AI food assistant. Main dishes dhoondhne, cart update karne aur order track karne mein aapki madad kar sakta hoon."
    if text in {"what is your name", "what s your name", "who are you", "introduce yourself"}:
        return "I’m Genie, Twiggy’s AI food assistant. I can find dishes, update your cart and track your orders."
    if re.fullmatch(r"(?:a+p|tum) kya (?:kar sakte|kar sakti|karte|karti) (?:ho|hai|hain)", text):
        return "Main aapke budget aur diet ke hisaab se khana dhoondh sakta hoon. Cart aur order tracking mein bhi madad kar sakta hoon."
    greetings = {"hi", "hello", "hey", "gm", "good morning", "morning", "good afternoon", "good evening", "sup", "whats up", "what s up"}
    if text in greetings:
        return "Hi! I’m Genie. Tell me what you’d like to eat, your budget, or your preferred city."
    if text in {"thanks", "thank you", "ok", "okay", "cool", "great"}:
        return "You’re welcome. What would you like to order?"
    if text in {"help", "what can you do", "what do you do", "how are you"}:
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


async def _search(payload, db, emit=None, profile=None, providers: ProviderTurn | None = None):
    conversation_reply = _conversation_reply(payload.prompt)
    if conversation_reply:
        return GenieSearchResponse(reply=conversation_reply, filters={}, trace=["Preparing a conversational reply"], restaurants=[])
    normalized_prompt = re.sub(r"[^a-z ]", " ", payload.prompt.lower()).strip()
    normalized_prompt = re.sub(r"\s+", " ", normalized_prompt)
    if normalized_prompt in {"something nice", "anything", "anything is fine", "surprise me", "i am hungry", "im hungry", "food"}:
        return GenieSearchResponse(
            reply="What kind of food would you like? Tell me a dish, cuisine, city, budget, or delivery time.",
            filters={},
            trace=["Understanding your request", "Waiting for a food preference"],
            restaurants=[],
        )

    providers = providers or ProviderTurn()
    corrections: list[str] = []
    meal = meal_now() if wants_suggestions(payload.prompt) else None
    prompt = correct_food_spelling(normalize_request(payload.prompt), corrections)
    replies = getattr(payload, "replies", [])
    context = [normalize_request(turn) for index, turn in enumerate(payload.context)
               if index >= len(replies) or not replies[index]]
    excluded = set(profile.allergens if profile else [])
    for turn in [*context, prompt]:
        for term in EXCLUSION.findall(turn):
            excluded.add(term.removesuffix("s").replace("-", "_").replace(" ", "_"))
    if meal:
        city = profile.city if profile and profile.city.lower() != "unknown" else None
        intent = GenieIntent(city=city, max_price=profile.budget if profile else None)
    else:
        intent = await interpret_prompt(
            EXCLUSION.sub(" ", prompt).strip(),
            [EXCLUSION.sub(" ", turn).strip() for turn in context],
            emit,
            providers=providers,
        )
    understanding = "Understanding your request"
    if providers.local_search:
        understanding = "Interpreting your search locally"
        if providers.blocked:
            understanding += " · AI rate limit reached"
    filters = intent.model_dump(exclude_none=True, exclude={"query"})
    if profile and profile.diet in {"veg", "jain", "eggetarian"} and not filters.get("diet"):
        filters["diet"] = profile.diet
    query = intent.query
    if not query and not filters and not meal:
        return GenieSearchResponse(
            reply="What would you like to eat? Tell me a dish, cuisine, city, diet, or budget.",
            filters={},
            trace=[understanding, "Waiting for a food preference"],
            restaurants=[],
        )
    trace = [understanding, "Searching restaurants with MCP"]
    if meal:
        trace.append(f"Choosing dishes for {meal} in India")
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
        limit=12 if meal else 6,
    )
    async def collect(restaurants: list[dict], fuzzy: bool = False) -> list[GenieRestaurantResult]:
        found: list[GenieRestaurantResult] = []
        for restaurant in restaurants:
            menu = await get_menu_tool(db, restaurant["id"])
            eligible = menu.get("dishes", [])
            requested_diet = filters.get("diet")
            if requested_diet:
                eligible = [
                    dish for dish in eligible
                    if is_diet_compatible(
                        dish.get("veg_type", ""),
                        bool(dish.get("jain_friendly")),
                        requested_diet,
                    )
                ]
            if profile:
                eligible = [
                    dish for dish in eligible
                    if is_diet_compatible(dish["veg_type"], dish["jain_friendly"], profile.diet)
                ]
            if excluded:
                eligible = [dish for dish in eligible if not find_allergen_conflicts(dish["allergens"], list(excluded))]
            if "spicy" in prompt and "less spicy" not in prompt and "not spicy" not in prompt:
                eligible = [dish for dish in eligible if dish["spice_level"] >= 3]
            if isinstance(filters.get("max_price"), int):
                eligible = [dish for dish in eligible if dish.get("price", 0) <= filters["max_price"]]
            if query:
                threshold = 0.58 if fuzzy else 1
                eligible = [dish for dish in eligible if _dish_similarity(query, dish.get("name", "")) >= threshold]
            if meal:
                eligible = [dish for dish in eligible if any(word in dish["name"].lower() for word in MEALS[meal])]
            featured = max(eligible, key=lambda dish: (dish.get("rating") or 0, -(dish.get("price") or 0)), default=None)
            if featured is None:
                continue
            found.append(GenieRestaurantResult(
                **restaurant,
                featured_dish=GenieFeaturedDish(id=featured["id"], name=featured["name"], price=featured["price"]),
            ))
            if len(found) >= (3 if meal else 6):
                break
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
    if meal and recommendations:
        reply = f"For {meal}, try {recommendations[0].featured_dish.name} from {recommendations[0].name}."
    elif meal:
        reply = f"I couldn’t find a {meal} match for your preferences. What else sounds good?"
    elif recommendations:
        count = len(recommendations)
        reply = f"I found {count} {'place' if count == 1 else 'places'} for you."
        if re.search(r"\b(?:mujhe|muje|chahiye|dikhao|batao|mein|andar)\b", payload.prompt.lower()):
            reply = f"Aapke liye {count} {'option mila' if count == 1 else 'options mile'}. Kya add karna hai?"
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


async def _current_cards(db: AsyncSession, cards: list[GenieRecommendationInput]) -> list[GenieRecommendationInput]:
    """Preserve displayed positions while verifying catalog data before a cart edit."""
    if not cards:
        return []
    rows = await db.execute(
        select(Dish, Restaurant).join(Restaurant, Restaurant.id == Dish.restaurant_id)
        .where(Dish.id.in_([card.id for card in cards]))
    )
    catalog = {dish.id: (dish, restaurant) for dish, restaurant in rows}
    verified = []
    for card in cards:
        if card.id not in catalog:
            raise HTTPException(409, "The menu has changed. Please search again to refresh the options.")
        dish, restaurant = catalog[card.id]
        if (card.name != dish.name or (card.price is not None and card.price != dish.price)
                or (card.rating and round(card.rating, 1) != round(restaurant.rating, 1))
                or (card.restaurant_name and card.restaurant_name != restaurant.name)):
            raise HTTPException(409, "The recommendations have changed. Please refresh your search.")
        verified.append(GenieRecommendationInput(
            id=dish.id, name=dish.name, price=dish.price,
            restaurant_name=restaurant.name, rating=restaurant.rating,
        ))
    return verified


@router.post("/agent", response_model=GenieAgentResponse)
async def genie_agent(
    payload: GenieAgentRequest,
    user=Depends(get_current_app_user),
    db: AsyncSession = Depends(get_db),
    emit=None,
) -> GenieAgentResponse:
    """Interpret and execute one complete Genie action on the server."""
    providers = ProviderTurn()
    direct = direct_action(payload.prompt)
    pending_choice = "pending_quantity" in payload.state and bool(payload.recommendations)
    if pending_choice and re.fullmatch(r"#?\d+", payload.prompt.strip()):
        direct = GenieAction(action="add_to_cart")
    action = direct or await interpret_action(
        payload.prompt, payload.context, payload.recommendations, payload.replies,
        recent_cart_edit=bool(payload.state.get("last_dish")),
        providers=providers,
        awaiting_choice=pending_choice,
    )
    if payload.recommendations and not (direct and direct.action in {"conversation", "confirm_order"}):
        # "Order it" after an add reviews the existing cart, without adding it twice.
        reviewing_cart = direct and direct.action == "preview_order" and payload.state.get("last_dish")
        if not reviewing_cart:
            action = selection_action(payload.prompt, action, pending_choice, payload.recommendations)
    # A new request ends pending approvals. A model classification alone cannot authorize a purchase.
    state = {k: v for k, v in payload.state.items() if k in {"last_dish", "tracked_order_id"}}
    if direct and direct.action == "confirm_order":
        state.update({k: v for k, v in payload.state.items() if k in {
            "cancel_order_id", "confirmation_id", "high_value", "second_confirmation_id"
        }})
    elif action.action == "confirm_order":
        return GenieAgentResponse(reply="Please preview your cart first, then reply yes or haan.", action="conversation", state=state)
    if direct and direct.message == "decline":
        return GenieAgentResponse(reply="Theek hai. I’ve left your cart and orders unchanged.", action="conversation", state=state)
    if direct and direct.message == "greeting":
        return GenieAgentResponse(reply="Namaste! Aaj kya khana chahenge?", action="conversation", state=state)
    trace = ["Understanding your request", "Selecting a Twiggy action"]
    if action.provider == "local" and providers.blocked:
        trace[0] = "Interpreting your request locally · AI rate limit reached"
    if emit:
        emit(f"Action selected: {action.action.replace('_', ' ')}")

    local_reply = _conversation_reply(payload.prompt)
    if action.action == "conversation" or (action.action == "search" and local_reply):
        reply = action.message if action.action == "conversation" else ""
        if not reply:
            reply = local_reply
        if not reply:
            reply = (
                "I’ve hit an AI rate limit. I can still search menus, show your cart and track orders."
                if providers.blocked else
                "I’m having trouble connecting to the chat models. Could you rephrase that question?"
            )
        source = {"gemini": "Gemini", "groq": "Groq", "openrouter": "OpenRouter"}.get(action.provider)
        if source and action.action == "conversation":
            trace.append(f"Reply from {source}")
        else:
            trace.append("Local reply" if source else "Local reply · chat models unavailable")
        return GenieAgentResponse(reply=reply, action="conversation", trace=trace, state=state)

    profile = await db.get(Profile, user.id)
    if action.action == "search":
        if emit:
            emit("Searching restaurants with MCP")
        result = await _search(payload, db, profile=profile, providers=providers)
        if result.restaurants:
            state.pop("last_dish", None)
        return GenieAgentResponse(reply=result.reply, action="search", trace=result.trace, filters=result.filters, restaurants=result.restaurants, state=state)

    cart_updated = False
    preview_restaurant = None
    added = ""
    if action.action == "add_to_cart":
        cards = await _current_cards(db, payload.recommendations)
        selected, question = resolve_choice(payload.prompt, action, cards)
        if not selected and action.dish_name and action.position is None and action.rating is None and not any(
            action.dish_name.lower() in card.name.lower() for card in cards
        ):
            result = await _search(payload.model_copy(update={"prompt": action.dish_name}), db,
                                   profile=profile, providers=providers)
            if result.restaurants:
                state.pop("last_dish", None)
            return GenieAgentResponse(reply=result.reply, action="search", trace=result.trace,
                                      filters=result.filters, restaurants=result.restaurants, state=state)
        pending = payload.state.get("pending_quantity", "")
        quantity = action.quantity or (int(pending) if re.fullmatch(r"[1-9]|1[0-9]|20", pending) else 1)
        if not selected:
            if cards:
                state["pending_quantity"] = str(quantity)
            return GenieAgentResponse(reply=question, action="clarify", trace=trace, state=state)
        if emit:
            emit("Updating your cart")
        if action.clear_before:
            current_cart = await view_user_cart(db, user.id)
            for item in list(current_cart.items):
                await remove_cart_item(db, user.id, item.dish_id, commit=False)
        # The preview commits the cart and its confirmation in one transaction.
        await add_to_cart_tool(db, user.id, selected.id, quantity, commit=False)
        state["last_dish"] = selected.id
        cart_updated = True
        preview_restaurant = selected.restaurant_name
        trace.append("Updating your cart")
        added = f"Added to your cart from {selected.restaurant_name}. "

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
        if any(item.dish_id == state.get("last_dish") for item in items):
            state.pop("last_dish", None)
        return GenieAgentResponse(reply="Emptied your cart." if action.action == "clear_cart" else f"Removed {items[0].dish_name} from your cart.", action=action.action, trace=trace + ["Updating your cart"], state=state)

    if action.action == "change_quantity":
        if emit:
            emit("Updating your cart quantity")
        cart = await view_user_cart(db, user.id)
        lines = [item for item in cart.items if action.dish_name.lower() in {"", "it", "that"} or action.dish_name.lower() in item.dish_name.lower()]
        if len(lines) != 1 or action.quantity is None:
            return GenieAgentResponse(reply="Tell me the full name of the cart dish and the quantity you want.", action="change_quantity", trace=trace, state=state)
        await update_cart_item(db, user.id, lines[0].dish_id, UpdateCartItemRequest(quantity=action.quantity))
        state["last_dish"] = lines[0].dish_id
        if not payload.state.get("confirmation_id"):
            return GenieAgentResponse(reply=f"Your cart now has {action.quantity} × {lines[0].dish_name}.", action="change_quantity", trace=trace, state=state)
        # An edit while reviewing needs a new total and a fresh approval.
        cart_updated = True
        trace.append("Updating your cart quantity")

    if action.action == "preview_order" or cart_updated:
        if emit:
            emit("Preparing the cart preview")
        if profile is None or not profile.city or not profile.address:
            if cart_updated:
                await db.commit()
            return GenieAgentResponse(
                reply=added + "Please save your delivery city and address in Profile before checkout.",
                action="preview_order", trace=trace, state=state, cart_updated=cart_updated,
            )
        preview = await preview_user_order(db, user.id)
        if not preview_restaurant:
            restaurant = await db.get(Restaurant, preview.restaurant_id)
            preview_restaurant = restaurant.name if restaurant else None
        next_state = {**state, "confirmation_id": str(preview.confirmation_id), "high_value": str(preview.requires_second_confirmation).lower()}
        summary = ", ".join(f"{item.quantity} × {item.dish_name} ₹{item.line_total}" for item in preview.items)
        instruction = (
            "This total is above ₹2,000. Reply yes or haan to continue, then confirm again to place it."
            if preview.requires_second_confirmation else "Reply yes or haan to place the order."
        )
        return GenieAgentResponse(
            reply=f"{added}{summary}. Tax ₹{preview.tax_amount}, delivery ₹{preview.delivery_fee}, total ₹{preview.total_amount}. {instruction}",
            preview=preview, preview_restaurant=preview_restaurant, cart_updated=cart_updated,
            action="preview_order", trace=trace + ["Preparing the cart preview"], state=next_state,
        )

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
            return GenieAgentResponse(reply=f"This order is above ₹2,000. Reply yes again to approve ₹{second.total_amount} and place it.", action="confirm_order", trace=trace, state={**state, "second_confirmation_id": str(second.second_confirmation_id)})
        order = await place_user_order(db, user.id, PlaceOrderRequest(confirmation_id=UUID(confirmation_id), second_confirmation_id=UUID(state["second_confirmation_id"]) if state.get("second_confirmation_id") else None))
        return GenieAgentResponse(
            reply=f"Order #{str(order.id)[:8]} placed. Estimated delivery in {order.eta_minutes} minutes.",
            action="confirm_order", placed_order_id=str(order.id),
            trace=trace + ["Placing the confirmed order"], state={"tracked_order_id": str(order.id)},
        )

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
        except HTTPException as exc:
            detail = exc.detail.get("message") if isinstance(exc.detail, dict) else exc.detail
            message = detail if exc.status_code < 500 and isinstance(detail, str) else "Couldn’t complete that request."
            yield _sse("error", {"message": message})
            return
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
