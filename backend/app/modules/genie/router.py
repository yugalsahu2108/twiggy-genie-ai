import json
import asyncio
from contextlib import suppress
import re
from uuid import UUID
from collections.abc import AsyncIterator, Iterator

from fastapi import APIRouter, Depends, HTTPException
from app.modules.cart.schemas import AddCartItemRequest, UpdateCartItemRequest
from app.modules.cart.service import CartRestaurantConflict, add_item_to_cart, remove_cart_item, update_cart_item, view_user_cart
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_app_user
from app.guardrails.budget import stated_limit
from app.utils.pricing import calculate_order_totals
from app.db.database import get_db
from app.mcp_server.server import add_to_cart_tool, get_menu_tool, get_menus_tool, search_restaurants_tool
from app.modules.genie.ai import GenieAction, GenieIntent, ProviderTurn, correct_food_spelling, interpret_action, interpret_prompt, is_how_to
from app.modules.genie.language import direct_action, meal_now, normalize_request, wants_suggestions, wants_weather_suggestions
from app.modules.genie.search import SearchPlan, eligible_dish, exclusions, plan_search, rank_dishes, without_exclusions
from app.modules.genie.selection import cart_lines, requested_quantity, resolve_choice, selection_action
from app.modules.genie.schemas import GenieRecommendationInput
from app.modules.dishes.models import Dish
from app.modules.genie.schemas import GenieAddToCartRequest, GenieAgentRequest, GenieAgentResponse, GenieSearchRequest, GenieSearchResponse
from app.modules.confirmation.service import confirm_high_value_order, preview_user_order
from app.modules.orders.repository import get_orders_for_user
from app.modules.orders.schemas import CancelOrderRequest, PlaceOrderRequest
from app.modules.orders.service import cancel_user_order, place_user_order, track_user_order
from app.modules.restaurants.models import Restaurant
from app.modules.users.models import Profile
from app.modules.genie.weather import current_weather


router = APIRouter(prefix="/api/genie", tags=["Genie"])


def _sse(event: str, payload: object) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _finish_stream(response: GenieAgentResponse | GenieSearchResponse, draft: str = "") -> Iterator[str]:
    # Commerce replies depend on validated tool results. Keep structured UI
    # state exclusively in the last event, even if the reply arrived early.
    if not response.reply.startswith(draft):
        yield _sse("reset", {})
        draft = ""
    for part in re.findall(r"\s*\S+|\s+$", response.reply[len(draft):]):
        yield _sse("delta", {"text": part})
    yield _sse("complete", response.model_dump(mode="json"))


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


def _clarification(prompt: str) -> str | None:
    text = " ".join(prompt.casefold().strip(" !?.,").split())
    if re.fullmatch(
        r"(?:(?:please|i want|find me|order|get me|suggest) )*"
        r"(?:something(?: nice| good| tasty)?|anything(?: is fine)?|surprise me|"
        r"i(?: am|'m|m) hungry|food)(?: please)?", text,
    ):
        return "What kind of food would you like?"
    return None


@router.post("/search", response_model=GenieSearchResponse)
async def genie_search(payload: GenieSearchRequest, db: AsyncSession = Depends(get_db)) -> GenieSearchResponse:
    return await _search(payload, db)


async def _search(payload, db, emit=None, profile=None, providers: ProviderTurn | None = None):
    conversation_reply = _conversation_reply(payload.prompt)
    if conversation_reply:
        return GenieSearchResponse(reply=conversation_reply, filters={}, trace=["Preparing a conversational reply"], restaurants=[])
    if question := _clarification(payload.prompt):
        return GenieSearchResponse(
            reply=question,
            filters={},
            trace=["Understanding your request", "Waiting for a food preference"],
            restaurants=[],
        )

    providers = providers or ProviderTurn()
    corrections: list[str] = []
    weather_mode = wants_weather_suggestions(payload.prompt)
    meal = meal_now() if wants_suggestions(payload.prompt) or weather_mode else None
    prompt = correct_food_spelling(normalize_request(payload.prompt, corrections), corrections)
    state = getattr(payload, "state", {})
    replies = getattr(payload, "replies", [])
    context = [normalize_request(turn) for index, turn in enumerate(payload.context)
               if index >= len(replies) or not replies[index]]
    quantity = requested_quantity(prompt)
    if quantity is not None and not 1 <= quantity <= 20:
        return GenieSearchResponse(reply="How many portions would you like, from 1 to 20?", filters={}, restaurants=[])
    parsed = GenieIntent() if meal else await interpret_prompt(
        without_exclusions(prompt), [without_exclusions(turn) for turn in context], emit, providers=providers,
    )
    plan = plan_search(prompt, parsed, state, context)
    if meal:
        plan = SearchPlan(
            quantity=plan.quantity,
            spice=plan.spice,
            excluded=plan.excluded,
            venue=plan.venue,
            intent=GenieIntent(
                city=plan.intent.city,
                cuisine=plan.intent.cuisine,
                diet=plan.intent.diet,
                max_price=stated_limit(prompt, state.get("max_total", "")) or (profile.budget if profile else None),
                max_eta=plan.intent.max_eta,
            ),
        )
    intent = plan.intent
    filters = intent.model_dump(exclude_none=True, exclude={"query"})
    if not intent.query and not filters and not meal and not plan.venue and not plan.spice and not plan.excluded:
        return GenieSearchResponse(
            reply="What kind of food would you like?", filters={}, restaurants=[],
            trace=["Waiting for a food preference"],
        )
    if intent.max_price is not None:
        filters["max_total"] = intent.max_price
    if profile and profile.diet in {"veg", "jain", "eggetarian"} and not filters.get("diet"):
        filters["diet"] = profile.diet
    if not intent.city and profile and profile.city and profile.city.lower() != "unknown":
        filters["city"] = profile.city
    latitude, longitude = payload.latitude, payload.longitude
    if profile and (latitude is None or longitude is None):
        latitude, longitude = getattr(profile, "latitude", None), getattr(profile, "longitude", None)
    weather = None
    if weather_mode:
        weather = await current_weather(intent.city or getattr(profile, "city", None))
    trace = ["Interpreting your search locally" if providers.local_search else "Understanding your request"]
    if providers.blocked and providers.local_search:
        trace[0] += " · AI rate limit reached"
    if weather_mode:
        trace.append(
            f"Weather context · {weather.condition} in {weather.city}"
            if weather else "Weather unavailable · using time-of-day fallback"
        )
    if emit:
        emit("Searching open restaurants")
    # Fetch every eligible venue before ranking. A restaurant's cheapest or
    # fastest dish may be different from the one that satisfies the request.
    raw = await providers.call("search_restaurants", search_restaurants_tool,
        db, q=plan.venue or None, city=filters.get("city"), cuisine=intent.cuisine,
        diet=filters.get("diet"), max_price=intent.max_price, max_eta=intent.max_eta,
        min_rating=intent.min_rating, latitude=latitude, longitude=longitude, limit=120,
    )
    restaurants = raw["restaurants"]
    trace.append(f"search_restaurants · {len(restaurants)} open restaurants")
    if emit:
        emit("Checking menus, ingredients and full prices")
    menus = await providers.call("get_menu", get_menus_tool, db, [row["id"] for row in restaurants]) if restaurants else {}
    trace.append(f"get_menu · {len(menus)} menus checked together")
    recommendations = rank_dishes(restaurants, menus, plan, profile, meal, weather.terms if weather else None)
    city = f" in {filters['city'].title()}" if filters.get("city") else ""
    if not recommendations:
        if plan.venue:
            reply = f"I couldn’t find a matching menu for {plan.venue.title()}{city}. Which restaurant should I try?"
        else:
            dish = f" for “{intent.query}”" if intent.query else ""
            budget = f" within ₹{intent.max_price} including fees" if intent.max_price else ""
            allergy = " with your allergy restrictions" if plan.excluded or (profile and profile.allergens) else ""
            retry = "Could you repeat the dish name or say “show me food”?" if dish else "Which other dish or city should I try?"
            reply = f"I couldn’t find a match{dish}{city}{budget}{allergy}. {retry}"
    elif plan.alternative:
        reply = f"I couldn’t find {intent.query}{city}. These are different dishes with a matching ingredient. Which option would you like instead?"
    elif weather:
        reply = (
            f"It is {weather.condition} in {weather.city} at {weather.temperature_c:.0f}°C. "
            f"For this weather, try {recommendations[0].featured_dish.name} from {recommendations[0].name}."
        )
    elif meal:
        reply = f"For {meal}, try {recommendations[0].featured_dish.name} from {recommendations[0].name}."
    else:
        count = len(recommendations)
        reply = f"I found {count} {'place' if count == 1 else 'places'}{city}."
        if re.search(r"\b(?:mujhe|muje|chahiye|dikhao|batao|mein|andar)\b", payload.prompt.lower()):
            reply = f"Aapke liye {count} {'option mila' if count == 1 else 'options mile'}. Kya add karna hai?"
    if recommendations:
        if plan.quantity > 1:
            reply += f" Prices shown are for {plan.quantity} portions, including tax and delivery."
        if any(r.featured_dish.estimated_total > 2000 for r in recommendations):
            reply += " Totals above ₹2,000 need two confirmations."
        if any(r.eta_basis == "city_center" for r in recommendations):
            reply += " Delivery estimates use the city centre. Choose “Use my location” for a closer estimate."
        if weather is None and weather_mode:
            reply += " Live weather is unavailable, so I used the time of day instead."
    elif weather is None and weather_mode:
        reply += " Live weather is unavailable, so I can still try a time-of-day suggestion."
    if corrections:
        reply = f"I read {', '.join(corrections)}. {reply}"
    return GenieSearchResponse(reply=reply, filters=filters, trace=trace, restaurants=recommendations,
                               memory=plan.model_dump_json(exclude_none=True))


@router.post("/search/stream")
async def genie_search_stream(payload: GenieSearchRequest, db: AsyncSession = Depends(get_db)) -> StreamingResponse:
    """Stream the search trace, reply text and final recommendations."""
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
        for event in _finish_stream(response):
            yield event

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


@router.post("/cart")
async def genie_add_to_cart(
    payload: GenieAddToCartRequest,
    user=Depends(get_current_app_user),
    db: AsyncSession = Depends(get_db),
):
    """Add Genie’s selected recommendation through the shared MCP cart tool."""
    return await add_to_cart_tool(db, user.id, payload.dish_id, payload.quantity, max_total=payload.max_total)


async def _current_cards(db: AsyncSession, cards: list[GenieRecommendationInput], plan: SearchPlan) -> list[GenieRecommendationInput]:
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
        if not restaurant.is_open:
            raise HTTPException(409, "A restaurant has closed. Please refresh your search.")
        if not eligible_dish({"veg_type": dish.veg_type, "jain_friendly": dish.jain_friendly,
                              "allergens": dish.allergens}, None, plan):
            raise HTTPException(409, "Your food restrictions changed. Please refresh the recommendations.")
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
) -> GenieAgentResponse:
    """Interpret and execute one complete Genie action on the server."""
    return await _agent_response(payload, user, db, ProviderTurn())


async def _agent_response(payload, user, db, providers: ProviderTurn) -> GenieAgentResponse:
    answer = await _run_agent(payload, user, db, providers.emit, providers)
    answer.tool_calls = providers.calls
    answer.estimated_tokens = providers.tokens
    return answer


async def _run_agent(payload: GenieAgentRequest, user, db: AsyncSession, emit, providers: ProviderTurn):
    direct = direct_action(payload.prompt)
    pending_choice = "pending_quantity" in payload.state and bool(payload.recommendations)
    plan = SearchPlan.restore(payload.state)
    if payload.card_search and payload.recommendations:
        card = SearchPlan.restore({"search": payload.card_search})
        card.apply_restrictions(plan)
        limits = [limit for limit in (card.intent.max_eta, plan.intent.max_eta) if limit is not None]
        card.intent.max_eta = min(limits, default=None)
        plan = card
    normalized = normalize_request(payload.prompt)
    if question := _clarification(payload.prompt):
        return GenieAgentResponse(
            reply=question, action="clarify", trace=["Waiting for a food preference"],
            state={k: v for k, v in payload.state.items() if k in {"search", "max_total", "tracked_order_id"}},
        )
    # Dietary constraints are actionable even if the model classifies them as small talk.
    blocked = exclusions(normalized)
    if blocked and not is_how_to(payload.prompt) and (not direct or direct.action == "add_to_cart"):
        direct = GenieAction(action="search")
    if not direct and plan.intent.query and re.fullmatch(
        r"(?:(?:what about|how about|in|from|near|instead|only) )*"
        r"(?:bengaluru|bangalore|mumbai|delhi|hyderabad|chennai|pune)(?: instead)?", normalized,
    ):
        direct = GenieAction(action="search")
    local_reply = _conversation_reply(payload.prompt)
    if local_reply and not direct:
        direct = GenieAction(action="conversation", message=local_reply)
    # A numbered reply resolves an edit against the original dish IDs, even
    # if the live cart has been reordered since the clarification.
    pending_lines = payload.state.get("edit_lines", "").split(",")
    choice = re.fullmatch(r"(?:#|option )?([1-9]\d?)", normalized)
    if choice and payload.state.get("edit_lines"):
        index = int(choice[1]) - 1
        if index >= len(pending_lines):
            return GenieAgentResponse(reply="Which listed cart item number do you mean?",
                                      action="clarify", state=payload.state)
        target = pending_lines[index]
        quantity = payload.state.get("edit_quantity", "")
        if re.fullmatch(r"[1-9]|1[0-9]|20", quantity):
            direct = GenieAction(action="change_quantity", dish_name="it", quantity=int(quantity))
        elif payload.state.get("edit_swap"):
            direct = GenieAction(action="swap_dish", dish_name="it", replacement=payload.state["edit_swap"])
        elif payload.state.get("edit_remove") == "true":
            direct = GenieAction(action="remove_from_cart", dish_name="it")
        if direct:
            payload = payload.model_copy(update={"state": {**payload.state, "last_dish": target}})
    if not direct and not payload.recommendations and re.match(r"^(?:please )?(?:order|get me|find|show me)\b", payload.prompt.lower()) and not re.search(
        r"\b(?:history|usual|again|previous|last|track|cancel|status|orders|cart|checkout|bill|repeat|before)\b", payload.prompt.lower()
    ):
        direct = GenieAction(action="search")
    if payload.recommendations and re.fullmatch(r"(?i)(?:please )?(?:add|order|choose|pick|take) (?:option |#)\d+(?: please)?", payload.prompt.strip()):
        direct = GenieAction(action="add_to_cart")
    if pending_choice and not direct and re.fullmatch(r"#?\d+", payload.prompt.strip()):
        direct = GenieAction(action="add_to_cart")
    command = payload.prompt.lower().strip(" .!?")
    replace_pending = bool(payload.state.get("pending_dish") and re.fullmatch(
        r"(?:yes |please )?replace (?:my |the )?cart(?: please)?", command
    ))
    replace_cart = replace_pending or bool(re.match(
        r"(?:(?:then|okay|please|yes|ok) )*(?:clear|empty|replace) (?:my |the )?cart(?: and|,)? (?:add|order|replace)\b", command
    ))
    if replace_cart and not direct and not is_how_to(payload.prompt):
        direct = GenieAction(action="add_to_cart", clear_before=True)
    # A bare dish name immediately after tracking or listing orders can
    # identify a past order. Keep order contents out of the model context.
    orders = None
    if not direct and payload.state.get("order_context") == "true" and not is_how_to(command):
        orders = await providers.call("order_history", get_orders_for_user, db, user.id)
        for order in orders:
            if any(command in {item.dish_name.casefold(), item.dish_name.partition(" (")[0].casefold()}
                   for item in order.items):
                direct = GenieAction(action="track_order", order_id=str(order.id))
                break
    action = direct or await interpret_action(
        payload.prompt, payload.context, payload.recommendations, payload.replies,
        recent_cart_edit=bool(payload.state.get("last_dish")),
        providers=providers,
        awaiting_choice=pending_choice,
    )
    if payload.recommendations and blocked and action.action in {"add_to_cart", "search"}:
        action = GenieAction(action="search")
    elif payload.recommendations and not (direct and direct.action in {"conversation", "confirm_order"}):
        # "Order it" after an add reviews the existing cart, without adding it twice.
        reviewing_cart = direct and direct.action == "preview_order" and payload.state.get("last_dish")
        if not reviewing_cart:
            action = selection_action(payload.prompt, action, pending_choice, payload.recommendations)
    # A new request ends pending approvals. A model classification alone cannot authorize a purchase.
    state = {k: v for k, v in payload.state.items() if k in {"last_dish", "tracked_order_id", "search"}}
    max_total = stated_limit(normalized, payload.state.get("max_total", ""))
    # Older cards can be selected after the user adds another restriction.
    all_blocked = set(plan.excluded) | blocked
    for turn in payload.context:
        all_blocked.update(exclusions(normalize_request(turn)))
    plan.excluded = sorted(all_blocked)
    if plan.excluded:
        state["search"] = plan.model_dump_json(exclude_none=True)
    if max_total is not None:
        state["max_total"] = str(max_total)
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
    if action.action == "search" or (
        action.action == "add_to_cart" and not payload.recommendations
        and (action.dish_name or requested_quantity(payload.prompt) or exclusions(payload.prompt))
    ):
        if emit:
            emit("Searching restaurants with MCP")
        result = await _search(payload, db, profile=profile, providers=providers)
        if result.memory:
            state["search"] = result.memory
            current = SearchPlan.restore(state)
            if result.restaurants and current.alternative:
                state["pending_quantity"] = str(current.quantity)
        if "max_total" in result.filters:
            state["max_total"] = str(result.filters["max_total"])
        if result.restaurants:
            state.pop("last_dish", None)
        return GenieAgentResponse(reply=result.reply, action="search", trace=result.trace, filters=result.filters, restaurants=result.restaurants, state=state)

    cart_updated = False
    preview_restaurant = None
    added = ""

    def clarify_line(lines, verb, **edit):
        if not lines:
            return GenieAgentResponse(reply=f"Which dish in your cart should I {verb}?", action="clarify", trace=trace, state=state)
        labels = ", ".join(f"#{i} {line.dish_name}" for i, line in enumerate(lines, 1))
        return GenieAgentResponse(
            reply=f"Which item should I {verb} — {labels}?", action="clarify", trace=trace,
            state={**state, "edit_lines": ",".join(line.dish_id for line in lines), **edit},
        )

    if action.action == "add_to_cart":
        cards = await _current_cards(db, payload.recommendations, plan)
        if replace_cart and payload.state.get("pending_dish") and (replace_pending or re.search(r"\b(?:new one|it|that one)\b", command)):
            position = next((i for i, card in enumerate(cards, 1) if card.id == payload.state["pending_dish"]), None)
            if not position:
                return GenieAgentResponse(reply="Which dish should replace your cart?", action="clarify", trace=trace, state=state)
            action = GenieAction(action="add_to_cart", position=position, clear_before=True)
        selected, question = resolve_choice(payload.prompt, action, cards)
        if not selected and action.dish_name and action.position is None and action.rating is None and not any(
            action.dish_name.lower() in card.name.lower() for card in cards
        ):
            result = await _search(payload.model_copy(update={"state": state}), db,
                                   profile=profile, providers=providers)
            if result.memory:
                state["search"] = result.memory
            if "max_total" in result.filters:
                state["max_total"] = str(result.filters["max_total"])
            if result.restaurants:
                state.pop("last_dish", None)
            return GenieAgentResponse(reply=result.reply, action="search", trace=result.trace,
                                      filters=result.filters, restaurants=result.restaurants, state=state)
        pending = payload.state.get("pending_quantity", "")
        quantity = requested_quantity(payload.prompt) or (
            int(pending) if re.fullmatch(r"[1-9]|1[0-9]|20", pending) else
            plan.quantity if plan.quantity > 1 else action.quantity or 1
        )
        if not 1 <= quantity <= 20:
            return GenieAgentResponse(reply="How many portions would you like, from 1 to 20?", action="clarify", trace=trace, state=state)
        if not selected:
            if cards:
                state["pending_quantity"] = str(quantity)
            return GenieAgentResponse(reply=question, action="clarify", trace=trace, state=state)
        if emit:
            emit("Updating your cart")
        if action.clear_before and replace_cart:
            current_cart = await providers.call("view_cart", view_user_cart, db, user.id)
            for item in list(current_cart.items):
                await providers.call("remove_from_cart", remove_cart_item, db, user.id, item.dish_id, commit=False)
        # The preview commits the cart and its confirmation in one transaction.
        try:
            await providers.call("add_to_cart", add_to_cart_tool, db, user.id, selected.id, quantity, commit=False, max_total=max_total)
        except CartRestaurantConflict:
            await db.rollback()
            return GenieAgentResponse(
                reply=f"Your cart is from another restaurant. Should I replace it with {quantity} × {selected.name} from {selected.restaurant_name}? Reply “replace my cart” to switch.",
                action="clarify", trace=trace, state={**state, "pending_dish": selected.id, "pending_quantity": str(quantity)},
            )
        state["last_dish"] = selected.id
        plan.quantity = 1
        state["search"] = plan.model_dump_json(exclude_none=True)
        cart_updated = True
        preview_restaurant = selected.restaurant_name
        trace.append("Updating your cart")
        added = f"Added to your cart from {selected.restaurant_name}. "

    if action.action in {"remove_from_cart", "clear_cart"}:
        if emit:
            emit("Updating your cart")
        cart = await providers.call("view_cart", view_user_cart, db, user.id)
        items = list(cart.items) if action.action == "clear_cart" else cart_lines(cart, action.dish_name, state.get("last_dish"))
        if not cart.items:
            state.pop("max_total", None)
            state.pop("search", None)
            return GenieAgentResponse(reply="Your cart is already empty.", action=action.action, trace=trace, state=state)
        if action.action == "remove_from_cart" and len(items) != 1:
            return clarify_line(items, "remove", edit_remove="true")
        for item in items:
            await providers.call("remove_from_cart", remove_cart_item, db, user.id, item.dish_id, commit=False)
        await db.commit()
        if any(item.dish_id == state.get("last_dish") for item in items):
            state.pop("last_dish", None)
        if len(items) == len(cart.items):
            state.pop("max_total", None)
            state.pop("search", None)
        return GenieAgentResponse(reply="Emptied your cart." if action.action == "clear_cart" else f"Removed {items[0].dish_name} from your cart.", action=action.action, trace=trace + ["Updating your cart"], state=state)

    if action.action == "change_quantity":
        if emit:
            emit("Updating your cart quantity")
        cart = await providers.call("view_cart", view_user_cart, db, user.id)
        lines = cart_lines(cart, action.dish_name, state.get("last_dish"))
        if not cart.items and payload.recommendations and action.quantity:
            return GenieAgentResponse(reply=f"Which option should I add {action.quantity} of?", action="clarify",
                                      trace=trace, state={**state, "pending_quantity": str(action.quantity)})
        if len(lines) != 1 and action.quantity:
            return clarify_line(lines, "change", edit_quantity=str(action.quantity))
        if action.quantity is None:
            return GenieAgentResponse(reply="How many portions would you like, from 1 to 20?",
                                      action="clarify", trace=trace, state=state)
        await providers.call("change_quantity", update_cart_item, db, user.id, lines[0].dish_id,
                             UpdateCartItemRequest(quantity=action.quantity, max_total=max_total), commit=False)
        state["last_dish"] = lines[0].dish_id
        cart_updated = True
        trace.append("Updating your cart quantity")

    if action.action == "swap_dish":
        if emit:
            emit("Finding a compatible replacement")
        cart = await providers.call("view_cart", view_user_cart, db, user.id)
        lines = cart_lines(cart, action.dish_name, state.get("last_dish"))
        if len(lines) != 1 or not cart.restaurant_id:
            return clarify_line(lines, "replace", edit_swap=action.replacement)
        line = lines[0]
        menu = await providers.call("get_menu", get_menu_tool, db, cart.restaurant_id)
        dishes = menu.get("dishes", [])
        original = next((d for d in dishes if d["id"] == line.dish_id), None)
        milder = re.search(r"\b(?:less spicy|mild(?:er)?|kam teekha)\b", (payload.prompt + " " + action.replacement).lower())
        target = re.sub(r"\b(?:something|less spicy|mild(?:er)?|kam teekha|a|the|please)\b", "",
                        without_exclusions(action.replacement.lower())).strip()
        if not target and not milder:
            return GenieAgentResponse(reply=f"What should replace {line.dish_name}?", action="clarify", trace=trace, state=state)
        limits = [n for n in (cart.max_total, max_total) if n is not None]
        candidates = [
            d for d in dishes if d["id"] != line.dish_id and eligible_dish(d, profile, plan)
            and (not milder or (original and d["spice_level"] < original["spice_level"]))
            and (not target or target in d["name"].lower())
            and (not limits or calculate_order_totals(cart.subtotal - line.line_total + line.quantity * d["price"]).total <= min(limits))
        ]
        if not candidates or not menu.get("is_open"):
            return GenieAgentResponse(reply="I couldn’t find a suitable replacement here. Which other dish should I try?",
                                      action="clarify", trace=trace, state=state)
        replacement = min(candidates, key=lambda d: (d["price"], -d["rating"]))
        await providers.call("remove_from_cart", remove_cart_item, db, user.id, line.dish_id, commit=False, replacing=True)
        await providers.call("add_to_cart", add_to_cart_tool, db, user.id, replacement["id"], line.quantity, commit=False, max_total=max_total)
        cart_updated = True
        state["last_dish"] = replacement["id"]
        added = f"Swapped {line.dish_name} for {replacement['name']}. "
        trace.append("Replacing your dish")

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
        preview = await providers.call(
            "preview_order", preview_user_order, db, user.id, max_total=max_total,
            excluded=plan.excluded, diet=plan.intent.diet, max_eta=plan.intent.max_eta,
            latitude=payload.latitude, longitude=payload.longitude,
        )
        if not preview_restaurant:
            restaurant = await db.get(Restaurant, preview.restaurant_id)
            preview_restaurant = restaurant.name if restaurant else None
        next_state = {**state, "confirmation_id": str(preview.confirmation_id), "high_value": str(preview.requires_second_confirmation).lower()}
        if preview.max_total is not None:
            next_state["max_total"] = str(preview.max_total)
        summary = ", ".join(f"{item.quantity} × {item.dish_name} ₹{item.line_total}" for item in preview.items)
        timing = ""
        if preview.eta_minutes is not None:
            label = {"city_center": "City-centre delivery estimate", "prep_only": "Preparation only"}.get(
                preview.eta_basis, "Estimated delivery")
            timing = f"{label} {preview.eta_minutes} minutes. "
        instruction = (
            "This total is above ₹2,000. Reply yes or haan to continue, then confirm again to place it."
            if preview.requires_second_confirmation else "Reply yes or haan to place the order."
        )
        return GenieAgentResponse(
            reply=f"{added}{summary}. Tax ₹{preview.tax_amount}, delivery ₹{preview.delivery_fee}, total ₹{preview.total_amount}. {timing}{instruction}",
            preview=preview, preview_restaurant=preview_restaurant, cart_updated=cart_updated,
            action="preview_order", trace=trace + ["Preparing the cart preview"], state=next_state,
        )

    if action.action == "confirm_order":
        if emit:
            emit("Validating your confirmation")
        if state.get("cancel_order_id"):
            cancelled = await providers.call("cancel_order", cancel_user_order, db, user.id, UUID(state["cancel_order_id"]), CancelOrderRequest(reason="Cancelled in Genie"))
            return GenieAgentResponse(reply=f"Order #{str(cancelled.id)[:8]} cancelled.", action="cancel_order", trace=trace, state={})
        confirmation_id = state.get("confirmation_id")
        if not confirmation_id:
            return GenieAgentResponse(reply="Ask me to preview your cart before placing an order.", action="confirm_order", trace=trace, state=state)
        if state.get("high_value") == "true" and not state.get("second_confirmation_id"):
            second = await providers.call("confirm_high_value_order", confirm_high_value_order, db, user.id, UUID(confirmation_id))
            return GenieAgentResponse(reply=f"This order is above ₹2,000. Reply yes again to approve ₹{second.total_amount} and place it.", action="confirm_order", trace=trace, state={**state, "second_confirmation_id": str(second.second_confirmation_id)})
        order = await providers.call("place_order", place_user_order, db, user.id, PlaceOrderRequest(confirmation_id=UUID(confirmation_id), second_confirmation_id=UUID(state["second_confirmation_id"]) if state.get("second_confirmation_id") else None))
        return GenieAgentResponse(
            reply=f"Order #{str(order.id)[:8]} placed. Estimated delivery in {order.eta_minutes} minutes.",
            action="confirm_order", placed_order_id=str(order.id),
            trace=trace + ["Placing the confirmed order"], state={"tracked_order_id": str(order.id)},
        )



    if orders is None:
        orders = await providers.call("order_history", get_orders_for_user, db, user.id)
    if action.action in {"track_order", "cancel_order"}:
        active = [order for order in orders if order.status not in {"DELIVERED", "CANCELLED"}]
        latest = orders[0] if orders else None
        if action.order_id:
            selected_order = next((order for order in orders if str(order.id).startswith(action.order_id)), None)
        elif re.search(r"\b(?:last|latest|most recent)\b", command) or (
            action.action == "track_order" and re.search(r"\brecent\b", command)
        ):
            selected_order = latest
        elif action.action == "track_order":
            selected_order = next(
                (order for order in active if str(order.id) == state.get("tracked_order_id")),
                active[0] if active else latest,
            )
        elif len(active) > 1:
            choices = ", ".join(f"#{str(order.id)[:8]}" for order in active[:5])
            return GenieAgentResponse(reply=f"Which order should I cancel ({choices})?", action="clarify", trace=trace, state=state)
        else:
            selected_order = active[0] if active else None
        if emit:
            emit("Checking your order status")
        if selected_order is None:
            reply = "I could not find an active order for that request."
            if action.action == "track_order":
                reply = "I couldn't find that order in your recent orders." if orders else "You have no orders yet."
            return GenieAgentResponse(reply=reply, action=action.action, trace=trace, state=state)
        if action.action == "cancel_order":
            return GenieAgentResponse(reply=f"Cancel order #{str(selected_order.id)[:8]}? Reply yes to confirm.", action="cancel_order", trace=trace, state={**state, "cancel_order_id": str(selected_order.id)})
        tracked = await providers.call("track_order", track_user_order, db, user.id, selected_order.id)
        items = ", ".join(f"{item.quantity} × {item.dish_name}" for item in tracked.items)
        reply = f"Order #{str(tracked.id)[:8]} is {tracked.status.replace('_', ' ').lower()}."
        if items:
            reply += f" You ordered {items}."
        state["order_context"] = "true"
        if tracked.status not in {"CANCELLED", "DELIVERED"}:
            reply += f" Estimated delivery is {tracked.eta_minutes} minutes."
            state["tracked_order_id"] = str(tracked.id)
        else:
            state.pop("tracked_order_id", None)
        return GenieAgentResponse(reply=reply, action="track_order", trace=trace, state=state)

    if action.action == "order_history":
        completed = [order for order in orders if order.status != "CANCELLED"]
        if not orders:
            reply = "You do not have any orders yet."
        elif not re.search(r"\b(?:how many|number of|count)\b", payload.prompt.lower()):
            recent_items = []
            for order in orders[:5]:
                for item in order.items:
                    recent_items.append(f"{item.quantity} × {item.dish_name}")
            reply = "Recently, you ordered " + ", ".join(recent_items[:8]) + "."
            state["order_context"] = "true"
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
    """Stream tool milestones and reply deltas, then one authoritative response.

    The trace contains user-facing tool/action milestones only. Provider reasoning
    and credentials are never sent to the browser.
    """
    async def events() -> AsyncIterator[str]:
        yield _sse("trace", {"message": "Understanding your request"})
        yield _sse("trace", {"message": "Selecting a Twiggy action"})
        queue: asyncio.Queue[str | None] = asyncio.Queue()
        draft = ""

        def trace(message: str) -> None:
            queue.put_nowait(_sse("trace", {"message": message}))

        def reply(text: str) -> None:
            nonlocal draft
            if not text.startswith(draft):
                # Discard partial output from a failed provider before retrying.
                queue.put_nowait(_sse("reset", {}))
                draft = ""
            if len(text) > len(draft):
                queue.put_nowait(_sse("delta", {"text": text[len(draft):]}))
                draft = text

        task = asyncio.create_task(_agent_response(payload, user, db, ProviderTurn(trace, reply)))
        task.add_done_callback(lambda _: queue.put_nowait(None))
        try:
            while (event := await queue.get()) is not None:
                yield event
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
        for event in _finish_stream(response, draft):
            yield event

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


@router.post("/swap/{source}/{target}")
async def swap_dish(source: str, target: str, user=Depends(get_current_app_user), db: AsyncSession = Depends(get_db)):
    cart = await view_user_cart(db, user.id)
    line = next((item for item in cart.items if item.dish_id == source), None)
    if not line or target == source:
        raise HTTPException(409, "Choose two different dishes and check your cart.")
    await remove_cart_item(db, user.id, source, commit=False, replacing=True)
    return await add_item_to_cart(db, user.id, AddCartItemRequest(dish_id=target, quantity=line.quantity))
