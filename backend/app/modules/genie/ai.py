import asyncio
import json
import logging
import re
import time
from difflib import SequenceMatcher
from email.utils import parsedate_to_datetime
from math import ceil
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field
from pydantic_core import from_json

from app.core.config import settings
from app.guardrails.budget import without_budget
from app.modules.genie.schemas import GenieRecommendationInput


logger = logging.getLogger(__name__)

# Distinctive search terms from the seeded menu. Keep ordinary words such as
# "butter" out of fuzzy matching so requests like "something better" stay intact.
_FOOD_WORDS = frozenset("""
    biryani dosa paratha chettinad chicken chilli paneer chocolate brownie chole
    bhature masala dabeli makhani custard hyderabadi sambar kadai khichdi
    mutton mysore tikka chikki prawn quinoa rasmalai schezwan noodles
    manchurian thali bhaji gulab jamun millet vegetarian eggetarian idli
""".split())
_CITIES = ("bengaluru", "bangalore", "karnataka", "mumbai", "delhi", "hyderabad", "chennai", "pune")
_SEARCH_WORDS = _FOOD_WORDS.union(_CITIES)
_ALIASES = {
    "dosaa": "dosa", "dosai": "dosa", "idly": "idli", "biriyani": "biryani",
    "dough sa": "dosa", "pan ear": "paneer", "mum bye": "mumbai", "bombay": "mumbai",
}
# Speech recognition sometimes breaks a single menu or city name into two words.
_ALIASES.update({
    word[:i] + " " + word[i:]: word
    for word in _SEARCH_WORDS for i in range(2, len(word) - 1)
})
_SEARCH_TOKEN = re.compile(r"\b(?:" + "|".join(map(re.escape, sorted(_ALIASES))) + r"|[a-z]{4,14})\b")
_DIGITS = "zero one two three four five six seven eight nine".split()
_SPOKEN_HUNDREDS = re.compile(
    r"\b(under|below|within|up to|less than|at most|budget of) ("
    + "|".join(_DIGITS[1:]) + r") hundred(?= (?:rupees?\b|in\b|from\b|without\b)|[.,!?]?$)"
)
_SEMANTIC_ALIASES = {
    "indian crepe": "dosa",
    "savory crepe": "dosa",
    "rice dish": "biryani",
    "spiced rice": "biryani",
    "fried dumpling": "vada",
    "lentil donut": "vada",
    "indian flatbread": "paratha",
}


def normalize_food_language(text: str) -> str:
    normalized = text.lower()
    for phrase, replacement in sorted(_SEMANTIC_ALIASES.items(), key=lambda item: -len(item[0])):
        normalized = re.sub(rf"\b{re.escape(phrase)}\b", replacement, normalized)
    return normalized


def correct_food_spelling(text: str, changes: list[str] | None = None) -> str:
    text = normalize_food_language(text)
    text = _SPOKEN_HUNDREDS.sub(lambda m: f"{m[1]} {_DIGITS.index(m[2]) * 100}", text)

    def correct(match: re.Match[str]) -> str:
        word = match.group().lower()
        if word in _ALIASES:
            return _ALIASES[word]
        if word in _SEARCH_WORDS:
            return match.group()
        # Adjacent key swaps can include the first letters, even on short
        # names like "dsoa". Only accept a unique dictionary match.
        swaps = {word[:i] + word[i:i + 2][::-1] + word[i + 2:] for i in range(len(word) - 1)}
        matches = swaps & _SEARCH_WORDS
        if len(matches) == 1:
            return next(iter(matches))
        if len(word) < 5:
            return word
        candidates = []
        for term in _SEARCH_WORDS:
            if term[:2] != word[:2] or abs(len(term) - len(word)) > 1:
                continue
            score = SequenceMatcher(None, word, term).ratio()
            threshold = 0.70 if term in _FOOD_WORDS and min(len(word), len(term)) >= 7 else 0.80
            if score >= threshold:
                candidates.append(term)
        return candidates[0] if len(candidates) == 1 else match.group()

    def replace(match: re.Match[str]) -> str:
        replacement = correct(match)
        if changes is not None and replacement != match.group().lower():
            changes.append(f"“{match.group()}” as “{replacement}”")
        return replacement

    return _SEARCH_TOKEN.sub(replace, text)


class GenieIntent(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, str_to_lower=True)
    query: str = Field(default="", max_length=300)
    city: str | None = Field(default=None, max_length=100)
    cuisine: str | None = Field(default=None, max_length=100)
    diet: Literal["veg", "jain", "eggetarian", "nonveg"] | None = None
    max_price: int | None = Field(default=None, ge=1, le=2147483647)
    max_eta: int | None = Field(default=None, ge=1, le=2147483647)
    min_rating: float | None = Field(default=None, ge=0, le=5)


class GenieAction(BaseModel):
    action: Literal[
        "search", "add_to_cart", "preview_order", "confirm_order", "track_order",
        "cancel_order", "change_quantity", "swap_dish", "remove_from_cart", "clear_cart", "usual", "order_history", "conversation",
    ] = "search"
    selection: Literal["first", "last", "highest_rating", "cheapest", "named"] | None = None
    position: int | None = Field(default=None, ge=1, le=20)
    dish_name: str = ""
    replacement: str = ""
    quantity: int | None = Field(default=None, ge=1, le=20)
    rating: float | None = Field(default=None, ge=0, le=5)
    clear_before: bool = False
    order_id: str = ""
    restaurant_name: str = ""
    message: str = Field(default="", max_length=900)
    provider: str = Field(default="local", exclude=True)


ACTION_TOOL = {
    "type": "function",
    "function": {
        "name": "genie_action",
        "description": "Choose one action. For conversation, also write the actual reply in message.",
        "parameters": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["search", "add_to_cart", "preview_order", "confirm_order", "track_order", "cancel_order", "change_quantity", "swap_dish", "remove_from_cart", "clear_cart", "usual", "order_history", "conversation"]},
                "selection": {"type": "string", "enum": ["first", "last", "highest_rating", "cheapest", "named"]},
                "position": {"type": "integer", "minimum": 1, "maximum": 20,
                             "description": "One-based card number only when the user refers to a position."},
                "dish_name": {"type": "string"}, "replacement": {"type": "string"},
                "quantity": {"type": "integer", "minimum": 1, "maximum": 20}, "rating": {"type": "number", "minimum": 0, "maximum": 5}, "clear_before": {"type": "boolean"},
                "order_id": {"type": "string"}, "restaurant_name": {"type": "string"},
                "message": {
                    "type": "string",
                    "description": "For conversation only. A short, direct answer or one clarification in the user's language.",
                },
            },
            "required": ["action"],
        },
    },
}


ACTION_INSTRUCTIONS = (
    "You are Genie, Twiggy's AI food assistant. Call genie_action once for the latest user turn. "
    "Understand informal English, Hindi and Romanized Hinglish, including spelling variations. "
    "Use previous turns only to resolve references. Never repeat an earlier action on a new question. "
    "Choose conversation for small talk, identity, explanations, how-to questions and general questions. "
    "For conversation you MUST supply message with your actual answer in 1-3 short sentences. "
    "Mirror the latest user's language and script, including Romanized Hinglish. Answer the question "
    "directly without a generic request for food preferences. If unclear, ask one specific question. "
    "You can help find food, change a cart, preview checkout, and track orders. Support includes "
    "voice input and playback in compatible browsers and group orders from a restaurant menu. "
    "Never claim a cart or order change, quote live availability, prices, or user records in conversation. "
    "Never give medical or allergy guarantees. Use search for food discovery and changes to search filters. "
    "Use order_history for past orders or counts, track_order for status, usual for favourites. "
    "Only select cart edits or cancellation for an explicit request to perform that action. "
    "For a request to order or pick a displayed recommendation use add_to_cart, which also previews checkout. "
    "Extract all requested constraints independently: position, exact restaurant rating, selection "
    "(cheapest or highest_rating), quantity, and any explicitly named dish or restaurant. "
    "For 'two of the third one rated 4.6' use quantity=2, position=3 and rating=4.6. "
    "Do not infer a position from rank, rating or quantity. Never invent a name or use a pronoun as a name. "
    "A request to compare options or find more food is not permission to add. "
    "Use preview_order for checkout. Only an explicit yes or haan after a preview can confirm. "
    "Orders above 2000 INR need a second confirmation. Omit message for non-conversation actions."
)


def _providers():
    return (
        ("gemini", settings.GEMINI_API_KEY, settings.GEMINI_MODEL,
         "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"),
        ("groq", settings.GROQ_API_KEY, settings.GROQ_MODEL,
         "https://api.groq.com/openai/v1/chat/completions"),
        ("openrouter", settings.OPENROUTER_API_KEY, settings.OPENROUTER_MODEL,
         "https://openrouter.ai/api/v1/chat/completions"),
    )


# The configured API keys are shared by all chats in this worker. Keep only
# a monotonic deadline and the next backoff interval per provider/model.
_cooldowns: dict[tuple[str, str], tuple[float, int]] = {}


def _retry_seconds(header: str, default: int) -> int:
    try:
        if header.isdecimal():
            return max(1, int(header))
        if header:
            return max(1, ceil(parsedate_to_datetime(header).timestamp() - time.time()))
    except (ValueError, TypeError, OverflowError, OSError):
        pass
    return default


class ProviderTurn:
    """Share rate limits across action selection and search for one message."""

    def __init__(self, emit=None, emit_reply=None):
        self.blocked: set[tuple[str, str]] = set()
        self.local_search = False
        self.emit = emit
        self.emit_reply = emit_reply
        self.calls: list[str] = []
        self.tokens = 0

    async def call(self, name, fn, *args, **kwargs):
        """Count dispatched commerce operations, including batched menu reads."""
        self.calls.append(name)
        if self.emit:
            self.emit(f"Calling {name}")
        return await fn(*args, **kwargs)

    def record_tokens(self, data, messages, tool):
        total = (data.get("usage") or {}).get("total_tokens")
        if isinstance(total, int) and total > 0:
            self.tokens += total
        else:
            # Some streaming providers omit usage. Estimate the full successful exchange.
            self.tokens += max(1, len(json.dumps([messages, tool, data.get("choices")], ensure_ascii=False)) // 4)

    def available(self):
        for name, secret, model, url in _providers():
            key = secret.get_secret_value().strip() if secret else ""
            if not key or key.startswith("your_"):
                continue
            provider = (name, model)
            deadline, _ = _cooldowns.get(provider, (0, 60))
            if provider in self.blocked or deadline > time.monotonic():
                self.blocked.add(provider)
                continue
            yield name, key, model, url

    def failed(self, stage: str, name: str, model: str, exc: Exception) -> None:
        # Never log the request, credentials or raw response body.
        if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 429:
            provider = (name, model)
            self.blocked.add(provider)
            now = time.monotonic()
            deadline, backoff = _cooldowns.get(provider, (0, 60))
            delay = _retry_seconds(exc.response.headers.get("Retry-After", "").strip(), backoff)
            if deadline <= now:
                _cooldowns[provider] = (now + delay, min(backoff * 2, 900))
            elif exc.response.headers.get("Retry-After"):
                # Concurrent requests may only extend the existing cooldown.
                _cooldowns[provider] = (max(deadline, now + delay), backoff)
            logger.warning("Genie %s provider=%s rate limited (429), cooldown=%ds",
                           stage, name, ceil(_cooldowns[provider][0] - now))
            return
        reason = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else type(exc).__name__
        logger.warning("Genie %s provider=%s failed (%s)", stage, name, reason)

    def succeeded(self, name: str, model: str) -> None:
        provider = (name, model)
        if provider in _cooldowns and _cooldowns[provider][0] <= time.monotonic():
            del _cooldowns[provider]


async def _stream_tool(client, url, headers, body, *, emit_reply=None, emit_search=None) -> dict:
    """Assemble one tool call. Only conversational message text can be shown early."""
    function = {"name": "", "arguments": ""}
    content = ""
    usage = None
    finished = False
    async with client.stream("POST", url, headers=headers, json={**body, "stream": True}) as response:
        response.raise_for_status()
        if "application/json" in response.headers.get("content-type", ""):
            # Some compatible endpoints return a regular completion even with stream=true.
            await response.aread()
            return response.json()
        async for line in response.aiter_lines():
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                finished = True
                break
            if not data:
                continue
            chunk = json.loads(data)
            if chunk.get("error"):
                raise ValueError("Provider stream failed")
            usage = chunk.get("usage") or usage
            for choice in chunk.get("choices", []):
                if choice.get("index", 0) != 0 or choice.get("finish_reason") in {"length", "content_filter", "error"}:
                    raise ValueError("Unexpected or incomplete provider response")
                if choice.get("finish_reason") in {"stop", "tool_calls", "function_call"}:
                    finished = True
                delta = choice.get("delta") or {}
                content += delta.get("content") or ""
                for call in delta.get("tool_calls") or []:
                    if call.get("index", 0) != 0:
                        raise ValueError("Unexpected extra tool call")
                    part = call.get("function") or {}
                    function["name"] += part.get("name") or ""
                    function["arguments"] += part.get("arguments") or ""
                    if emit_search and function["name"] == "search_restaurants":
                        emit_search(len(function["arguments"]))
                    if emit_reply and function["name"] == "genie_action":
                        # Chunks may split an escaped quote, a Unicode escape, or a field name.
                        try:
                            fields = from_json(function["arguments"], allow_partial="trailing-strings")
                        except ValueError:
                            continue
                        if isinstance(fields, dict) and fields.get("action") == "conversation":
                            text = fields.get("message")
                            if isinstance(text, str) and len(text) <= 900:
                                emit_reply(text.strip())
    if not finished:
        raise ValueError("Provider disconnected before completing the tool call")
    message = {"tool_calls": [{"function": function}], "content": content}
    return {"usage": usage, "choices": [{"message": message}]}


def _read_action(data: dict) -> GenieAction:
    message = data["choices"][0]["message"]
    calls = message["tool_calls"]
    if len(calls) != 1 or calls[0]["function"]["name"] != "genie_action":
        raise ValueError("Expected a single Genie action")
    action = GenieAction.model_validate_json(calls[0]["function"]["arguments"], strict=True)
    if "action" not in action.model_fields_set:
        raise ValueError("Missing action")
    if action.action == "conversation":
        # Some providers put the final answer beside the tool call.
        answer = action.message.strip() or message.get("content")
        if not isinstance(answer, str) or not answer.strip() or len(answer) > 900:
            raise ValueError("Missing conversation reply")
        action.message = answer.strip()
    return action


def is_how_to(prompt: str) -> bool:
    return bool(re.search(
        r"\b(?:how (?:do i|can i|does|to)|how would i|kaise|kaisey|कैसे)\b",
        prompt.lower(),
    ))


def _fallback_action(prompt: str) -> GenieAction:
    text = prompt.lower().strip()
    if is_how_to(text) or re.match(r"^(?:who|why|what (?:are|does|can you do)|"
                                   r"a+p|tum|tu|kyun|kyu|kaun|kon|koun|a+pka|tumhara)\b", text):
        return GenieAction(action="conversation")
    if re.fullmatch(r"(?:yes|confirm|yes please)", text):
        return GenieAction(action="confirm_order")
    if re.search(r"\b(?:checkout|check out|preview (?:my )?(?:cart|order)|place (?:my )?order|order now)\b", text):
        return GenieAction(action="preview_order")
    if re.search(r"\b(?:track|status|where).*\border\b", text):
        return GenieAction(action="cancel_order" if "cancel" in text else "track_order")
    if re.match(r"^(?:what is|what's|can you explain|tell me about)\b", text):
        return GenieAction(action="conversation")
    if re.search(r"\b(?:how many|number of|list|show|count).*(?:orders?|past orders?|order history)\b", text):
        return GenieAction(action="order_history")
    if re.search(r"\b(?:what|which).*(?:ordered|bought|purchased)\b|\b(?:recent|latest|last)\s+orders?\b", text):
        return GenieAction(action="order_history")
    if re.search(r"\b(?:empty|clear|remove everything|empty out)\b.*\bcart\b", text) and not re.search(r"\b(?:add|order|replace)\b", text):
        return GenieAction(action="clear_cart")
    if re.search(r"\b(?:remove|delete|take out)\b", text):
        name = re.sub(r".*?\b(?:remove|delete|take out)\b", "", text).replace("from my cart", "").strip()
        return GenieAction(action="remove_from_cart", dish_name=name)
    if re.search(r"\b(?:usual|ordered before|order history)\b", text):
        match = re.search(r"\b(?:from|at)\s+(.+)$", text)
        return GenieAction(action="usual", restaurant_name=match.group(1).strip() if match else "")
    if re.search(r"\b(?:swap|replace)\b", text):
        match = re.search(r"(?:swap|replace)\s+(.+?)\s+(?:for|with)\s+(.+)", text)
        return GenieAction(action="swap_dish", dish_name=match.group(1) if match else "", replacement=match.group(2) if match else "")
    quantity = re.search(r"\b(?:make|change|set)\s+(.+?)\s+(one|two|three|four|five|\d+)\b", text)
    if quantity:
        words = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
        count = words[quantity.group(2)] if quantity.group(2) in words else int(quantity.group(2))
        return GenieAction(action="change_quantity", dish_name=quantity.group(1), quantity=count if 1 <= count <= 20 else None)
    if re.search(r"\b(?:add|include|put|select|choose|take)\b", text):
        if re.search(r"highest|top|best|maximum|highest-rated", text):
            return GenieAction(action="add_to_cart", selection="highest_rating")
        rating = re.search(r"(\d+(?:\.\d+)?)\s*(?:rating|stars?)", text)
        if rating and float(rating.group(1)) <= 5:
            return GenieAction(action="add_to_cart", selection="named", rating=float(rating.group(1)))
        clear_before = bool(re.search(r"(?:empty|clear|remove).*cart", text))
        return GenieAction(action="add_to_cart", selection="first" if re.search(r"it|that|first|new one", text) else "named", dish_name=re.sub(r".*?\b(?:add|include|put|select|choose|take|get)\b", "", text).strip(), clear_before=clear_before)
    if re.fullmatch(r"(?:hi|hello|hey|gm|morning|sup|thanks|thank you|okay|ok|help)", text):
        return GenieAction(action="conversation")
    return GenieAction(action="search")


async def interpret_action(
    prompt: str,
    context: list[str] | None = None,
    recommendations: list[GenieRecommendationInput] | None = None,
    replies: list[str] | None = None,
    recent_cart_edit: bool = False,
    providers: ProviderTurn | None = None,
    awaiting_choice: bool = False,
) -> GenieAction:
    # Keep deterministic account-history questions out of the provider's
    # broader tracking classification.
    explain = is_how_to(prompt)
    if not explain and re.search(r"\b(?:how many|number of|list|show|count).*\borders?\b|\b(?:what|which).*(?:ordered|bought|purchased)\b|\b(?:recent|latest|last)\s+orders?\b", prompt.lower()):
        return GenieAction(action="order_history")
    messages = [{"role": "system", "content": ACTION_INSTRUCTIONS}]
    if recommendations:
        # Only numeric card metadata goes to the model. Match untrusted menu
        # and restaurant names locally and keep dish IDs out of model output.
        cards = [
            {"position": i, "rating": round(item.rating, 1), "price_inr": item.price}
            for i, item in enumerate(recommendations, 1)
        ]
        messages[0]["content"] += " Latest displayed options in order: " + json.dumps(cards)
        if awaiting_choice:
            messages[0]["content"] += " The user was asked which option to add. A specific choice answers that question."
    else:
        messages[0]["content"] += " There are no recommendations yet. Search for requested dishes first."
    if recent_cart_edit:
        messages[0]["content"] += (
            " A dish was previously added to the cart. When the user asks to proceed with it, "
            "choose preview_order. Do not search again or add a duplicate. A new dish request "
            "still needs its own search or selection."
        )
    if explain:
        messages[0]["content"] += " This is a how-to question. Choose conversation and explain the steps."
    for index, turn in enumerate(context or []):
        messages.append({"role": "user", "content": turn})
        if replies and index < len(replies) and replies[index]:
            messages.append({"role": "assistant", "content": replies[index]})
    messages.append({"role": "user", "content": prompt})
    providers = providers or ProviderTurn()
    timeout_seconds = settings.GENIE_ACTION_TIMEOUT_SECONDS
    async with httpx.AsyncClient(timeout=timeout_seconds) as client:
        for name, key, model, url in providers.available():
            try:
                async with asyncio.timeout(timeout_seconds):
                    body = {"model": model, "messages": messages, "tools": [ACTION_TOOL], "tool_choice": "required"}
                    headers = {"Authorization": f"Bearer {key}"}
                    if providers.emit_reply:
                        # A reference to a recommendation can override the model's action locally.
                        data = await _stream_tool(
                            client, url, headers, body,
                            emit_reply=providers.emit_reply if not recommendations or explain else None,
                        )
                    else:
                        response = await client.post(url, headers=headers, json=body)
                        response.raise_for_status()
                        data = response.json()
                    providers.record_tokens(data, messages, ACTION_TOOL)
                    action = _read_action(data)
                    if explain and action.action != "conversation":
                        raise ValueError("How-to requests cannot execute actions")
            except (httpx.HTTPError, TimeoutError, ValueError, TypeError, KeyError, IndexError) as exc:
                if providers.emit_reply:
                    providers.emit_reply("")
                providers.failed("action", name, model, exc)
                continue
            providers.succeeded(name, model)
            action.provider = name
            logger.info("Genie action provider=%s action=%s", name, action.action)
            return action
    logger.info("Genie action provider=local")
    return _fallback_action(prompt)


def _normalize_intent(intent: GenieIntent) -> GenieIntent:
    query = correct_food_spelling(intent.query)
    query = re.sub(r"\b(?:under|within|in|ready in)?\s*\d+\s*(?:minutes?|mins?)\b", " ", query)
    query = re.sub(r"\b(?:under|below|less than|within|up to)\s*(?:₹|rs\.?|inr)?\s*[\d,]+", " ", query)
    query = re.sub(r"\b(vegetarian|vegan|veg|jain|eggetarian|non[ -]?veg(?:etarian)?)\b", "", query)
    query = re.sub(r"\b(?:a|an|the|that|arrive|arrives|ready|minutes?|light|lunch|dinner|breakfast|meal|food|something|anything|nice|good|tasty|spicy|please|office|order)\b", "", query)
    query = re.sub(r"\b(?:for\s+)?(?:one|two|three|four|five|six|seven|eight|nine|ten|\d+)\b", "", query)
    query = re.sub(r"\b(?:for|of|plates?|servings?|portions?|delivered|delivery|in|me|and|some)\b", " ", query)
    return intent.model_copy(update={"query": " ".join(re.findall(r"\w+", query))})


_ETA = re.compile(
    r"\b(?:(?:ready|delivery|in|within|under)\s*(?:under|within)?\s*)?(\d+)\s*(?:min|minute)s?\b",
    re.I,
)


def without_search_limits(prompt: str) -> str:
    return without_budget(_ETA.sub(" ", prompt))


def _fallback_intent(prompt: str) -> GenieIntent:
    text = prompt.strip().lower()
    filters: dict[str, Any] = {}
    eta = _ETA.search(text)
    text = _ETA.sub(" ", text)
    budget = re.search(r"(?:under|below|less than|within)\s*₹?\s*(\d+)", text)
    if budget and 0 < int(budget.group(1)) <= 2147483647:
        filters["max_price"] = int(budget.group(1))
    if eta and 0 < int(eta.group(1)) <= 2147483647:
        filters["max_eta"] = int(eta.group(1))
    if re.search(r"\bjain\b", text):
        filters["diet"] = "jain"
    elif re.search(r"\bnon[ -]?veg(?:etarian)?\b", text):
        filters["diet"] = "nonveg"
    elif re.search(r"\b(?:vegetarian|veg|vegan)\b", text):
        filters["diet"] = "veg"
    elif "egg" in text:
        filters["diet"] = "eggetarian"
    elif any(word in text for word in ("chicken", "mutton", "non veg", "non-veg")):
        filters["diet"] = "nonveg"
    cuisines = ("south indian", "north indian", "street food", "seafood", "chinese", "healthy", "desserts")
    if re.search(r"\bdesserts?\b", text):
        filters["cuisine"] = "desserts"
    for cuisine in cuisines:
        if cuisine in text:
            filters["cuisine"] = cuisine
            break
    for city in _CITIES:
        if city in text:
            filters["city"] = "Bengaluru" if city in {"bangalore", "karnataka"} else city.title()
            break
    query = without_budget(text)
    query = re.sub(r"\b(?:what about|how about|desserts?|from|at|could|can|you|want|bring|send|give|delivered|deliver|suggest|recommend|mild|less|not|options?|more)\b", " ", query)
    query = re.sub(r"[^a-z0-9 -]", " ", query)
    query = re.sub(r"\b(order|get|am|like|would|some|instead|only|rs|rupees)\b", "", query)
    query = re.sub(r"\b(vegetarian|vegan|veg|jain|eggetarian|non[ -]?veg(?:etarian)?)\b", "", query)
    for term in (*cuisines, *_CITIES):
        query = query.replace(term, "")
    query = re.sub(r"\b(a|an|the|that|arrive|arrives|ready|minutes?|find|show|me|something|anything|food|restaurant|restaurants|please|i|want|to|eat|under|with|no|peanuts|dairy|in|near|around|for|and|or|any|other|place|places|somewhere|anywhere|city|light|lunch|dinner|breakfast|meal|nice|good|tasty|spicy|office|order|one|two|three|four|five|six|seven|eight|nine|ten)\b", "", query)
    return _normalize_intent(GenieIntent(query=" ".join(query.split()), **filters))


def _local_search(turns: list[str]) -> GenieIntent:
    criteria: dict[str, Any] = {}
    for turn in turns:
        if turn.lower().strip(" !?.") in {"hi", "hey", "hello", "thanks", "okay", "ok", "thank you"}:
            continue
        current = _fallback_intent(turn)
        if current.query or current.cuisine:
            criteria.pop("query", None)
            criteria.pop("cuisine", None)
        criteria.update(current.model_dump(exclude_none=True, exclude_defaults=True))
    return GenieIntent(**criteria)


SEARCH_TOOL = {
    "type": "function",
    "function": {
        "name": "search_restaurants",
        "description": "Find matching dishes in open Indian restaurants. Omit unspecified filters.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Dish name only, or empty for broad searches."},
                "city": {"type": "string", "description": "Use Bengaluru for Bangalore."},
                "cuisine": {"type": "string"},
                "diet": {"type": "string", "enum": ["veg", "jain", "eggetarian", "nonveg"]},
                "max_price": {"type": "integer", "description": "Maximum dish price in rupees."},
                "max_eta": {"type": "integer", "description": "Maximum minutes."},
                "min_rating": {"type": "number", "description": "Minimum restaurant rating out of five."},
            },
            "required": ["query"],
        },
    },
}


def _read_search_call(data: dict) -> GenieIntent:
    calls = data["choices"][0]["message"]["tool_calls"]
    if len(calls) != 1 or calls[0]["function"]["name"] != "search_restaurants":
        raise ValueError("Expected one restaurant search")
    intent = _normalize_intent(GenieIntent.model_validate_json(calls[0]["function"]["arguments"], strict=True))
    if "query" not in intent.model_fields_set or not any(intent.model_dump().values()):
        raise ValueError("Missing search criteria")
    return intent


async def interpret_prompt(
    prompt: str, context: list[str] | None = None, emit=None, providers: ProviderTurn | None = None,
) -> GenieIntent:
    """Fail over only during planning. The router executes the validated search once."""
    prior_turns = [correct_food_spelling(turn.strip()) for turn in (context or []) if turn.strip()]
    effective_prompt = "\n".join([*(f"Earlier user request: {turn}" for turn in prior_turns), f"Latest user request: {prompt}"])
    messages = [
        {"role": "system", "content": (
            "Call search_restaurants once. Preserve explicit dietary, location, time and "
            "budget constraints. Keep dish names such as masala dosa or chicken biryani "
            "in query. Do not infer extra filters or invent dishes. The latest user request "
            "may be a follow-up such as 'in Mumbai' or 'make it two'. Combine it with the "
            "earlier user request when preserving constraints."
        )},
        {"role": "user", "content": effective_prompt},
    ]
    providers = providers or ProviderTurn()
    timeout_seconds = settings.GENIE_SEARCH_TIMEOUT_SECONDS
    async with httpx.AsyncClient(timeout=timeout_seconds) as client:
        for name, key, model, url in providers.available():
            try:
                async with asyncio.timeout(timeout_seconds):
                    body = {"model": model, "messages": messages, "tools": [SEARCH_TOOL], "tool_choice": "required"}
                    headers = {"Authorization": f"Bearer {key}"}
                    if emit is None:
                        response = await client.post(url, headers=headers, json=body)
                        response.raise_for_status()
                        data = response.json()
                        providers.record_tokens(data, messages, SEARCH_TOOL)
                        intent = _read_search_call(data)
                    else:
                        data = await _stream_tool(
                            client, url, headers, body,
                            emit_search=lambda size: emit(f"{name} · receiving search parameters ({size} characters)"),
                        )
                        providers.record_tokens(data, messages, SEARCH_TOOL)
                        intent = _read_search_call(data)
            except (httpx.HTTPError, TimeoutError, ValueError, TypeError, KeyError, IndexError) as exc:
                providers.failed("search", name, model, exc)
                continue
            providers.succeeded(name, model)
            logger.info("Genie search provider=%s", name)
            return intent

    providers.local_search = True
    logger.info("Genie search provider=local")
    return _local_search([*prior_turns, prompt])
