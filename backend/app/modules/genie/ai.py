import asyncio
import logging
import re
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import settings


logger = logging.getLogger(__name__)


class GenieIntent(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, str_to_lower=True)
    query: str = Field(default="", max_length=300)
    city: str | None = Field(default=None, max_length=100)
    cuisine: str | None = Field(default=None, max_length=100)
    diet: Literal["veg", "jain", "eggetarian", "nonveg"] | None = None
    max_price: int | None = Field(default=None, ge=1, le=2147483647)
    max_eta: int | None = Field(default=None, ge=1, le=2147483647)
    min_rating: float | None = Field(default=None, ge=0, le=5)


def _normalize_intent(intent: GenieIntent) -> GenieIntent:
    query = intent.query.lower()
    query = re.sub(r"\b(vegetarian|vegan|veg|jain|eggetarian|non[ -]?veg(?:etarian)?)\b", "", query)
    query = re.sub(r"\b(under|below|less than|within)\s*₹?\s*\d+\b", "", query)
    query = re.sub(r"\b(?:ready|delivery|in)\s*(?:under|within)?\s*\d+\s*(?:min|minute)s?\b", "", query)
    return intent.model_copy(update={"query": " ".join(query.split())})


def _fallback_intent(prompt: str) -> GenieIntent:
    text = prompt.strip().lower()
    filters: dict[str, Any] = {}
    budget = re.search(r"(?:under|below|less than|within)\s*₹?\s*(\d+)", text)
    if budget and 0 < int(budget.group(1)) <= 2147483647:
        filters["max_price"] = int(budget.group(1))
    eta = re.search(r"(?:ready|delivery|in)\s*(?:under|within)?\s*(\d+)\s*(?:min|minute)", text)
    if eta and 0 < int(eta.group(1)) <= 2147483647:
        filters["max_eta"] = int(eta.group(1))
    if re.search(r"\bnon[ -]?veg(?:etarian)?\b", text):
        filters["diet"] = "nonveg"
    elif any(word in text for word in ("vegetarian", "veg", "vegan")):
        filters["diet"] = "veg"
    elif "jain" in text:
        filters["diet"] = "jain"
    elif "egg" in text:
        filters["diet"] = "eggetarian"
    elif any(word in text for word in ("chicken", "mutton", "non veg", "non-veg")):
        filters["diet"] = "nonveg"
    cuisines = ("south indian", "north indian", "street food", "seafood", "chinese", "healthy", "desserts", "biryani")
    cities = ("bengaluru", "bangalore", "mumbai", "delhi", "hyderabad", "chennai", "pune")
    for cuisine in cuisines:
        if cuisine in text:
            filters["cuisine"] = cuisine
            break
    for city in cities:
        if city in text:
            filters["city"] = "Bengaluru" if city == "bangalore" else city.title()
            break
    query = re.sub(r"(?:under|below|less than|within)\s*₹?\s*\d+", "", text)
    query = re.sub(r"(?:ready|delivery|in)\s*(?:under|within)?\s*\d+\s*(?:min|minute)s?", "", query)
    query = re.sub(r"\b(vegetarian|vegan|veg|jain|eggetarian|non[ -]?veg(?:etarian)?)\b", "", query)
    for term in (*cuisines, *cities):
        query = query.replace(term, "")
    query = re.sub(r"\b(find|show|me|something|food|restaurant|restaurants|please|i|want|under|with|no|peanuts|dairy|in|near|around|for|and|or)\b", "", query)
    return _normalize_intent(GenieIntent(query=" ".join(query.split()), **filters))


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


async def interpret_prompt(prompt: str) -> GenieIntent:
    """Fail over only during planning. The router executes the validated search once."""
    providers = (
        ("gemini", settings.GEMINI_API_KEY, settings.GEMINI_MODEL,
         "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"),
        ("groq", settings.GROQ_API_KEY, settings.GROQ_MODEL,
         "https://api.groq.com/openai/v1/chat/completions"),
        ("openrouter", settings.OPENROUTER_API_KEY, settings.OPENROUTER_MODEL,
         "https://openrouter.ai/api/v1/chat/completions"),
    )
    messages = [
        {"role": "system", "content": (
            "Call search_restaurants once. Preserve explicit dietary, location, time and "
            "budget constraints. Keep dish names such as masala dosa or chicken biryani "
            "in query. Do not infer extra filters or invent dishes."
        )},
        {"role": "user", "content": prompt},
    ]
    async with httpx.AsyncClient(timeout=5) as client:
        for name, secret, model, url in providers:
            key = secret.get_secret_value().strip() if secret else ""
            if not key or key.startswith("your_"):
                continue
            try:
                async with asyncio.timeout(5):
                    response = await client.post(
                        url,
                        headers={"Authorization": f"Bearer {key}"},
                        json={"model": model, "messages": messages,
                              "tools": [SEARCH_TOOL], "tool_choice": "required"},
                    )
                    response.raise_for_status()
                    intent = _read_search_call(response.json())
            except (httpx.HTTPError, TimeoutError, ValueError, TypeError, KeyError, IndexError) as exc:
                # Avoid logging credentials, user prompts or raw model output.
                reason = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else type(exc).__name__
                logger.warning("Genie provider %s failed (%s)", name, reason)
                continue
            logger.info("Genie search provider=%s", name)
            return intent

    logger.info("Genie search provider=local")
    return _fallback_intent(prompt)
