"""Common Romanized Hindi and mixed-language ordering requests."""
import re
from datetime import datetime, timedelta, timezone

from app.modules.genie.ai import GenieAction, is_how_to

IST = timezone(timedelta(hours=5, minutes=30))
MEALS = {
    "breakfast": ("idli", "dosa", "upma", "paratha", "vada", "sprouts"),
    "lunch": ("thali", "rice", "biryani", "salad", "bowl", "chole"),
    "evening snack": ("chaat", "puri", "pav", "dabeli", "roll", "vada"),
    "dinner": ("biryani", "dal", "paneer", "chicken", "thali", "curry", "khichdi"),
    "late-night bite": ("roll", "noodles", "khichdi", "salad", "brownie", "dosa"),
}


def meal_now() -> str:
    hour = datetime.now(IST).hour
    if 5 <= hour < 11:
        return "breakfast"
    if 11 <= hour < 16:
        return "lunch"
    if 16 <= hour < 19:
        return "evening snack"
    if 19 <= hour < 23:
        return "dinner"
    return "late-night bite"


def wants_suggestions(text: str) -> bool:
    return bool(re.fullmatch(
        r"(?:what should i (?:eat|order)(?: right now| now)?|suggest (?:a meal|something)(?: for)? now"
        r"|(?:abhi |aaj )?kya (?:khaa?u+n?|order karu+n?)|abhi kuch suggest karo|suggest a meal for right now)",
        text.lower().strip(" ?.!")
    ))


def wants_weather_suggestions(text: str) -> bool:
    normalized = text.lower().strip(" ?!.")
    weather_word = re.search(
        r"\b(?:weather|rain|rainy|raining|hot|cold|temperature|mausam|baarish|barish|barsaat|garmi|thand)\b",
        normalized,
    )
    food_word = re.search(
        r"\b(?:eat|order|food|meal|suggest|recommend|kha+u+n?|khana|khau|khaana|dish)\b",
        normalized,
    )
    return bool(weather_word and food_word)


# Only interpret a misheard introduction before a food request. A name
# such as "Mia" elsewhere (for example after "from") stays untouched.
_MISHEARD_INTRO = re.compile(
    r"^(?:the|show|give|get|find|bring) (?:mia|meah|mee a)(?= (?:food|meal|something|some food)\b)"
)


def normalize_request(text: str, corrections: list[str] | None = None) -> str:
    """Keep dish names, numbers and constraints for the normal search parser."""
    text = text.lower().strip(" ?!.,")
    if intro := _MISHEARD_INTRO.match(text):
        if corrections is not None:
            corrections.append(f"“{intro[0]}” as “show me”")
        text = "show me" + text[intro.end():]
    text = re.sub(r"\b(?:pea nuts?|penuts?|peenuts?)\b", "peanuts", text)
    text = re.sub(r"\bi['’]m\b", "i am", text)
    text = re.sub(r"₹?\s*(\d+)\s*(?:rs\.?|rupees|rupaye|rupay)?\s*(?:ke|se)\s*(?:andar|kam|neeche|niche|tak)\b", r" under \1", text)
    text = re.sub(r"(\d+)\s*(?:minute?s?|mins?)\s*(?:me|mein|mai)\b", r"in \1 minutes", text)
    text = re.sub(r"\b(?:shakahari|shaakahari)\b", "vegetarian", text)
    text = re.sub(r"\b(?:teekha|tikha|teekhi|chatpata)\b", "spicy", text)
    text = re.sub(r"\b(?:nashta|naashta)\b", "breakfast", text)
    text = re.sub(r"\b(?:bina|bagair)\b", "without", text)
    text = re.sub(r"\b(?:moongfali|mungfali)\b", "peanuts", text)
    text = re.sub(r"\b(peanuts?|eggs?|soy|dairy|gluten|shellfish) nahi+n? (?:chahiye|chaiye)\b", r"without \1", text)
    text = re.sub(r"\border kar ?do$", "", text)
    text = re.sub(r"\b(?:mujhe|muje|mere liye|chahiye|chahie|chaiye|dikhao|dikha do|batao|dhundo|"
                  r"khana hai|khani hai|khane ke liye|kuch|wala|wali|mein|mai|se|ka|ki|ke|mil sakta hai)\b", " ", text)
    return " ".join(text.split())


def direct_action(prompt: str) -> GenieAction | None:
    text = " ".join(prompt.lower().strip(" .?!,").split())
    if re.fullmatch(r"(?:yes|yes please|yes confirm|haan|ha|han|haan ji|haan confirm|ji haan|हाँ|हां)", text):
        return GenieAction(action="confirm_order")
    if is_how_to(text):
        return None
    if re.match(r"^(?:please )?(?:do not|don't|dont|never|don’t|no,? please don’t) (?:add|order|place|swap|remove|change|clear|cancel|replace)\b", text):
        return GenieAction(action="conversation", message="decline")
    swap = re.fullmatch(r"(?:please )?(?:swap|replace|switch) (.+?) (?:for|with|to) (.+)", text)
    if swap:
        return GenieAction(action="swap_dish", dish_name=swap[1], replacement=swap[2])
    if re.fullmatch(r"(?:(?:yes|ok|okay|please) )*add (?:it|that|this|one|that one|this one)(?: to (?:my |the )?cart)?(?: please)?", text):
        return GenieAction(action="add_to_cart")
    if re.fullmatch(r"(?:please )?(?:make|set|change) (?:it|that|this|the quantity)(?: to)? (?:one|two|three|four|five|\d+)(?: please)?", text):
        value = text.removesuffix(" please").split()[-1]
        quantity = int(value) if value.isdigit() else ["one", "two", "three", "four", "five"].index(value) + 1
        return GenieAction(action="change_quantity", quantity=quantity if 1 <= quantity <= 20 else None)
    if re.fullmatch(r"(?:please )?(?:show|view|preview|review|check|what(?:'s| is) in)(?: me)? (?:the |my )?(?:cart|bill|basket)(?: please)?", text):
        return GenieAction(action="preview_order")
    if re.fullmatch(r"(?:please )?(?:empty|clear) (?:my |the )?(?:cart|basket)(?: please)?", text):
        return GenieAction(action="clear_cart")
    if re.fullmatch(r"(?:please )?(?:delete|remove|take out) (?:it|this|that)(?: from (?:my |the )?cart)?", text):
        return GenieAction(action="remove_from_cart", dish_name="it")
    if re.search(r"\b(?:how many|number of|count)\b.*\borders?\b", text):
        return GenieAction(action="order_history")
    if re.search(r"\b(?:moongfali|mungfali|peanuts?|eggs?|soy|dairy|gluten|shellfish) nahi+n? (?:chahiye|chaiye)\b", text):
        return GenieAction(action="search")
    if re.search(r"\b(?:nahi+n?|mat|no thanks|do not|don't)\b", text) or text in {"no", "nah", "नहीं"}:
        return GenieAction(action="conversation", message="decline")
    if re.fullmatch(r"(?:namaste|namaskar|kaise ho|kya haal hai|hello ji)", text):
        return GenieAction(action="conversation", message="greeting")
    if wants_weather_suggestions(text):
        return GenieAction(action="search")
    if wants_suggestions(text):
        return GenieAction(action="search")
    if _MISHEARD_INTRO.match(text) or text == "show me food":
        return GenieAction(action="search")
    if re.match(r"^(?:why|what does)\b", text):
        return None
    # Only match whole checkout requests. A named dish such as "order dosa"
    # still needs selection, whereas "order it" reviews the current cart.
    checkout = re.sub(r"[,!]+", " ", text)
    checkout = " ".join(checkout.split())
    if re.fullmatch(
        r"(?:(?:ok|okay|yes|haan|please|pls|plz|can you|could you|go ahead and) )*"
        r"(?:checkout|check out|(?:preview|review) (?:my |the )?(?:cart|order)|"
        r"place (?:my |the |this |that )?order|order (?:it|this|that|these|them|this one|that one|now)|"
        r"proceed (?:to|with) (?:checkout|(?:the |my )?order)|"
        r"(?:mera )?(?:cart|bill) dikhao|(?:mera |isko |ise |ye |yeh |wahi )?order (?:place |confirm )?kar ?do)"
        r"(?: for me)?(?: now)?(?: please| pls| plz)?",
        checkout,
    ):
        return GenieAction(action="preview_order")
    if re.search(r"\border kar ?do$", text):
        return GenieAction(action="search")
    if re.fullmatch(r"(?:mera |my )?order (?:cancel karo|cancel kar ?do)|cancel my order", text):
        return GenieAction(action="cancel_order")
    if re.fullmatch(r"(?:please )?(?:show (?:me )?)?(?:my )?(?:last|latest|(?:most )?recent) order(?: please)?", text):
        return GenieAction(action="track_order")
    if re.search(
        r"\b(?:track|where(?: is|'s)|status (?:of|for)) (?:the |my )?(?:(?:most )?recent |latest |last )?"
        r"(?:food|delivery|order)\b|\b(?:food|delivery|order) status\b|\border (?:kaha+n?|kab|track|ka status)\b",
        text,
    ):
        reference = re.search(r"(?:#|\border (?:id )?)([a-f0-9]{8}(?:(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})?)\b", text)
        return GenieAction(action="track_order", order_id=reference[1] if reference else "")
    if re.fullmatch(r"(?:mera )?cart (?:khali|khaali|clear) (?:karo|kar ?do)", text):
        return GenieAction(action="clear_cart")
    remove = re.fullmatch(r"(?:cart se )?(.+?) (?:cart se )?(?:hatao|hata do|remove karo)", text)
    if remove:
        return GenieAction(action="remove_from_cart", dish_name=remove[1])
    quantity = re.fullmatch(r"(?:(?:isko|ise|quantity) )?(ek|do|teen|chaar|paanch|\d+) kar ?do", text)
    if quantity:
        numbers = {"ek": 1, "do": 2, "teen": 3, "chaar": 4, "paanch": 5}
        count = numbers.get(quantity[1]) or int(quantity[1])
        return GenieAction(action="change_quantity", quantity=count if 1 <= count <= 20 else None)
    if re.fullmatch(r"(?:haan |please )?(?:cart (?:me|mein) )?(?:add karo|add kar ?do|daal do|dal do)", text):
        return GenieAction(action="add_to_cart")
    add = re.fullmatch(r"(?:(?:cart (?:me|mein)) )?(.+?) (?:cart (?:me|mein) )?(?:add karo|add kar ?do|daal do|dal do|lelo)", text)
    if add:
        name = add[1]
        if re.search(r"highest|best|sabse (?:accha|achha|badhiya)", name):
            return GenieAction(action="add_to_cart", selection="highest_rating")
        if name in {"pehla", "pehli", "pehla wala", "first wala", "first", "pehle wala"}:
            return GenieAction(action="add_to_cart", selection="first")
        if name in {"ye", "yeh", "isko", "ise", "ye wala", "wahi"}:
            return GenieAction(action="add_to_cart")
        return GenieAction(action="add_to_cart", selection="named", dish_name=name)
    if re.search(r"\b(?:dikhao|dhundo|khana hai|khani hai)\b", text) and not re.search(r"\b(?:kaise|kyun|kyu)\b", text):
        return GenieAction(action="search")
    return None
