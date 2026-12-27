"""Resolve a conversational selection against the last displayed cards, in order."""
import re

from app.modules.genie.ai import GenieAction, is_how_to
from app.modules.genie.schemas import GenieRecommendationInput

_ORDINALS = {
    "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6,
    "pehla": 1, "pehli": 1, "dusra": 2, "doosra": 2, "teesra": 3,
}
_COUNTS = {word: number for number, word in enumerate(
    "one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split(), 1
)}
_POSITION = re.compile(
    r"\b(" + "|".join(_ORDINALS) + r")\b|\b(\d+)(?:st|nd|rd|th)\b|"
    r"(?:#|\b(?:option|number|card|choice|result)\s*#?\s*)(\d+)\b"
)
_RATING = re.compile(
    r"(?:\b(?:rating|rated|stars?)\s*(?:of\s*)?|★\s*)(\d+(?:\.\d+)?)\b|"
    r"\b(\d+(?:\.\d+)?)\s*[- ]?(?:rating|rated|stars?|★)|\b([0-5]\.\d)\b"
)
_QUANTITY = re.compile(
    r"\b(?:add|order|get|take|send|bring|buy|want|give|quantity)\s+(?:me\s+)?"
    r"(\d+|" + "|".join(_COUNTS) + r")\b(?!\.\d|\s*(?:stars?|rating|rated|rupees))|"
    r"\b(\d+|" + "|".join(_COUNTS) + r")\s+(?:of|portions?|plates?|servings?)\b"
)
_REQUEST = re.compile(
    r"^(?:(?:yes|ok(?:ay)?|please|pls|can you|could you|i(?:'ll| will)|just|kindly)\s+)*"
    r"(?:order|add|pick|take|choose|buy|get|give|send|bring|go with)\b|"
    r"\b(?:order|add)\s+kar\s*do$"
)
_REFERENCE = set("it this that these those one ones option wala wali the please me for to cart my of from with rating rated highest cheapest best last".split())


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.casefold()))


def requested_quantity(prompt: str) -> int | None:
    text = prompt.casefold()
    match = _QUANTITY.search(text)
    if match:
        value = match[1] or match[2]
    else:
        match = re.search(r"\bfor\s+(\d+|" + "|".join(_COUNTS) + r")\s*(?:people|persons?)?\s*[.!?]*$", text)
        if not match:
            return None
        value = match[1]
        if value.isdigit() and int(value) > 20 and not re.search(r"people|persons?", text):
            return None
    return int(value) if value.isdigit() else _COUNTS[value]


def selection_action(
    prompt: str, action: GenieAction, pending: bool, cards: list[GenieRecommendationInput],
) -> GenieAction:
    """Fill gaps in a tool call using explicit choices, including during local fallback."""
    text = " ".join(prompt.casefold().strip(" .?!,").replace(",", " ").split())
    if action.action not in {"search", "conversation", "preview_order", "add_to_cart", "confirm_order"}:
        return action
    if is_how_to(text) or re.search(r"\b(?:no|not|never|don't|dont|nahi|mat|cancel|avoid|without|except)\b", text):
        return action if action.action != "add_to_cart" else GenieAction(action="conversation", message="I’ve left your cart unchanged.")
    positions = {
        _ORDINALS[word] if word else int(ordinal or number)
        for word, ordinal, number in _POSITION.findall(text)
    }
    if pending and text.lstrip("#").isdecimal():
        positions.add(int(text.lstrip("#")))
    ratings = {float(a or b or c) for a, b, c in _RATING.findall(text)}
    rank = None
    if re.search(r"\b(?:cheapest|least expensive|lowest[- ]price[d]?|sabse sasta)\b", text):
        rank = "cheapest"
    elif re.search(r"\b(?:highest|best|top)[- ]?(?:rated|rating|one)?\b", text):
        rank = "highest_rating"
    elif re.search(r"\blast\b", text):
        rank = "last"

    count = _QUANTITY.search(text)
    tokens = _words(text)
    named = any(_words(c.name) <= tokens or (c.restaurant_name and _words(c.restaurant_name) <= tokens) for c in cards)
    reference = bool(positions or ratings or rank or named or re.search(r"\b(?:it|that|this|those|these)\b", text))
    question = bool(re.match(r"^(?:show|find|what|which|why|how|search|compare|does|is|are|tell me about)\b", text))
    if question and action.action == "add_to_cart":
        return GenieAction(action="conversation", message="Which option would you like to add?")
    # A new search or a general question must not mutate a cart merely
    # because it mentions a price, rating or option number.
    if action.action != "add_to_cart":
        if not reference or not (_REQUEST.search(text) or (pending and not question)):
            return action
        if re.search(r"\b(?:history|status|previous|again|under|above|within|at least|or more)\b", text):
            return action
    if len(positions) > 1 or len(ratings) > 1 or any(r > 5 for r in ratings):
        return GenieAction(action="conversation", message="Which single option number should I add?")
    position = next(iter(positions), None if rank or ratings else action.position)
    quantity = action.quantity
    if count:
        value = count[1] or count[2]
        quantity = int(value) if value.isdecimal() else _COUNTS[value]
    if quantity is not None and not 1 <= quantity <= 20:
        return GenieAction(action="conversation", message="How many portions would you like, from 1 to 20?")
    dish = action.dish_name
    # Local fallback may have supplied the entire clause as a dish name.
    if reference and (action.provider == "local" or _POSITION.search(dish.lower()) or _RATING.search(dish.lower())):
        dish = ""
    # A model can guess a name or infer a rank from a card. Keep explicit
    # references authoritative and resolve mentioned names from the catalog.
    selection = action.selection
    restaurant = action.restaurant_name
    if positions or ratings or rank:
        selection = rank
        dish = restaurant = ""
        if pending and not count and (positions or ratings):
            quantity = None
    elif reference:
        # Pronouns and names do not authorize a provider to break a tie.
        selection = None
        position = None
        action = action.model_copy(update={"rating": None})
        if not named:
            dish = restaurant = ""
    return action.model_copy(update={
        "action": "add_to_cart", "position": position,
        "rating": next(iter(ratings), None if positions or rank else action.rating),
        "selection": selection, "quantity": quantity, "dish_name": dish, "restaurant_name": restaurant,
        "clear_before": action.clear_before and bool(re.search(r"\b(?:clear|empty|replace|remove)\b.*\bcart\b", text)),
    })


def resolve_choice(
    prompt: str, action: GenieAction, cards: list[GenieRecommendationInput],
) -> tuple[GenieRecommendationInput | None, str]:
    """Intersect constraints. Never substitute a nearby rating or silently break a tie."""
    if not cards:
        return None, "Which dish would you like me to find first?"
    matches = list(enumerate(cards, 1))
    position = action.position
    if position is None and action.selection in {"first", "last"}:
        position = 1 if action.selection == "first" else len(cards)
    if position is not None and not 1 <= position <= len(cards):
        return None, f"I showed {len(cards)} options. Which option number do you want?"
    if action.rating is not None:
        matches = [(i, c) for i, c in matches if round(c.rating, 1) == action.rating]
    # Match actual dish/restaurant words independently of model extraction.
    tokens = _words(_RATING.sub(" ", _POSITION.sub(" ", prompt.casefold())))
    names = [_words(c.name + " " + c.restaurant_name) for c in cards]
    mentioned = {w for w in (tokens & set.union(*names)) - _REFERENCE if w.isalpha()}
    if mentioned:
        matches = [(i, c) for i, c in matches if mentioned <= names[i - 1]]
    full_names = [c.restaurant_name for c in cards if c.restaurant_name and _words(c.restaurant_name) <= tokens]
    if full_names:
        matches = [(i, c) for i, c in matches if c.restaurant_name in full_names]
    for field, label in (("name", action.dish_name), ("restaurant_name", action.restaurant_name)):
        words = _words(label) - _REFERENCE
        if words:
            matches = [(i, c) for i, c in matches if words <= _words(getattr(c, field))]
    if matches and action.selection == "highest_rating":
        best = max(round(c.rating, 1) for _, c in matches)
        matches = [(i, c) for i, c in matches if round(c.rating, 1) == best]
    elif matches and action.selection == "cheapest":
        if any(c.price is None for _, c in matches):
            return None, "I don’t have every price. Which option number should I add?"
        cheapest = min(c.price for _, c in matches)
        matches = [(i, c) for i, c in matches if c.price == cheapest]
    if position is not None:
        matches = [(i, c) for i, c in matches if i == position]
    if len(matches) == 1:
        return matches[0][1], ""
    if not matches:
        return None, "I couldn’t match all those details. Which option number should I add?"
    numbers = ", ".join(f"#{i}" for i, _ in matches)
    return None, f"Several options match ({numbers}). Which number should I add?"


def cart_lines(cart, label: str, last_dish: str | None):
    """Resolve pronouns against a real cart line, leaving ambiguous edits for clarification."""
    words = _words(label) - {"please", "from", "in", "cart", "my", "the", "to", "dish"}
    if words <= {"this", "that", "it", "one", "last"}:
        if last_dish:
            return [item for item in cart.items if item.dish_id == last_dish]
        return list(cart.items)
    return [item for item in cart.items if words <= _words(item.dish_name)]

