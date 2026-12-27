"""Validated conversation filters and dish-level recommendation ranking."""
import re
from difflib import SequenceMatcher
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from app.guardrails.allergens import find_allergen_conflicts, normalize_allergen
from app.guardrails.budget import stated_limit
from app.guardrails.diet import is_diet_compatible
from app.modules.genie.ai import GenieIntent, _fallback_intent, without_search_limits
from app.modules.genie.language import MEALS
from app.modules.genie.schemas import GenieFeaturedDish, GenieRestaurantResult
from app.modules.genie.selection import requested_quantity
from app.utils.pricing import calculate_order_totals


_ALLERGEN = r"(?:peanuts?|groundnuts?|tree[ _-]nuts?|nuts?|soy(?:a|beans?)?|dairy|milk|gluten|shellfish|eggs?)"
_LIST = rf"{_ALLERGEN}(?:\s*(?:[,/&](?:\s*(?:and|or)\b)?|\band\b|\bor\b)\s*{_ALLERGEN})*"
_EXCLUSION = re.compile(
    rf"\b(?:without|no|avoid|allergic to|allergy to|exclude|free of|free from)\s+({_LIST})\b"
    rf"|\b({_LIST})[ -](?:free|allerg(?:y|ies))\b", re.I,
)
_VENUE = re.compile(
    r"\b(?:from|at)\s+([a-z][\w'’-]*(?:\s+[a-z][\w'’-]*){1,5}\s+\d+)\b"
    r"(?!\.\d|\s*(?:stars?|rating|people|portions?|plates?|servings?)\b)", re.I,
)


def exclusions(text: str) -> set[str]:
    blocked = {
        normalize_allergen(name)
        for match in _EXCLUSION.finditer(text)
        for name in re.findall(_ALLERGEN, match[1] or match[2], re.I)
    }
    if blocked & {"nut", "nuts"}:
        blocked.difference_update({"nut", "nuts"})
        blocked.update({"tree_nut", "peanut"})
    return blocked


def without_exclusions(text: str) -> str:
    clean = _EXCLUSION.sub(" ", text).strip()
    return re.sub(r"\bi(?:'m| am| have)(?: an?)?\s*[,.;]*$", "", clean, flags=re.I).strip(" ,.")


class SearchPlan(BaseModel):
    intent: GenieIntent = Field(default_factory=GenieIntent)
    quantity: int = Field(default=1, ge=1, le=20)
    spice: Literal["mild", "spicy"] | None = None
    excluded: list[str] = Field(default_factory=list, max_length=40)
    venue: str = Field(default="", max_length=150)
    alternative: bool = False

    @classmethod
    def restore(cls, state: dict[str, str]):
        try:
            return cls.model_validate_json(state.get("search", ""), strict=True)
        except ValidationError:
            return cls()

    def apply_restrictions(self, previous: "SearchPlan") -> None:
        self.excluded = sorted(set(self.excluded).union(previous.excluded))
        diets = ("jain", "veg", "eggetarian", "nonveg", None)
        self.intent.diet = min(self.intent.diet, previous.intent.diet, key=diets.index)


def plan_search(prompt: str, parsed: GenieIntent, state: dict[str, str], context: list[str]) -> SearchPlan:
    """An explicit current constraint wins over a model guess or an earlier turn."""
    last = SearchPlan.restore(state)
    food_request = without_exclusions(prompt)
    local = _fallback_intent(food_request)
    # Only a restaurant's own number should be part of its name. Keep the
    # original prompt for enforcing the user's budget and delivery deadline.
    names = without_search_limits(food_request)
    venue = _VENUE.search(names)
    # "Show me food" starts a fresh list even if a previous transcript
    # left an unrecognized dish in the conversation or model response.
    refinement = not local.query and not local.cuisine and not venue
    fresh_list = refinement and re.match(
        r"^(?:please )?(?:show|find|give|get|bring|suggest|recommend) (?:me )?(?:some )?(?:food|meal|something)\b",
        prompt, re.I,
    )
    inherited = last.intent if refinement else GenieIntent()
    query = parsed.query or local.query
    # A broad request describes properties rather than a dish called "spicy".
    if fresh_list or (local.cuisine and not local.query):
        query = ""
    elif refinement:
        query = inherited.query or (parsed.query if context and "search" not in state else "")
    elif local.query and (not parsed.query or set(local.query.split()) <= set(parsed.query.split())):
        query = local.query
    if venue:
        query = _fallback_intent(names[:venue.start()]).query
    limit = stated_limit(prompt, state.get("max_total", ""))
    eta = local.max_eta or parsed.max_eta or inherited.max_eta
    if limit is None:
        limit = parsed.max_price or inherited.max_price
        if limit == eta and local.max_eta and not local.max_price:
            limit = None
    spice = last.spice if refinement else None
    if re.search(r"\b(?:less spicy|not spicy|mild|no spice)\b", prompt):
        spice = "mild"
    elif re.search(r"\b(?:spicy|hot and spicy)\b", prompt):
        spice = "spicy"
    excluded = set()
    for turn in [*context, prompt]:
        excluded.update(exclusions(turn))
    # Model guesses and dish words (e.g. "chicken") must not relax a previous diet.
    plan = SearchPlan(
        intent=GenieIntent(
            query=query, city=local.city or parsed.city or last.intent.city,
            cuisine=local.cuisine or inherited.cuisine or (parsed.cuisine if not query and not plan_is_broad(prompt) else None),
            diet=local.diet or parsed.diet,
            min_rating=parsed.min_rating if parsed.min_rating is not None else inherited.min_rating,
            max_price=limit, max_eta=eta,
        ),
        quantity=requested_quantity(prompt) or (last.quantity if refinement else 1),
        spice=spice, excluded=sorted(excluded),
        venue=venue[1] if venue else (last.venue if refinement and not fresh_list else ""),
    )
    plan.apply_restrictions(last)
    return plan


def plan_is_broad(prompt: str) -> bool:
    return bool(re.search(r"\b(?:anything|something|food|lunch|dinner|breakfast|meal)\b", prompt))


def eligible_dish(dish: dict, profile, plan: SearchPlan) -> bool:
    for diet in (plan.intent.diet, profile.diet if profile else None):
        if diet and not is_diet_compatible(dish["veg_type"], dish["jain_friendly"], diet):
            return False
    blocked = plan.excluded + (profile.allergens if profile else [])
    return not find_allergen_conflicts(dish["allergens"], blocked)


def match_level(query: str, name: str) -> int:
    """Prefer all requested words, then spelling corrections, then labelled alternatives."""
    terms = set(query.lower().split())
    words = set(re.findall(r"\w+", name.lower()))
    if not terms or terms <= words:
        return 3
    if all(word in words or (len(word) >= 4 and any(
        word[0] == candidate[0] and SequenceMatcher(None, word, candidate).ratio() >= 0.75
        for candidate in words
    )) for word in terms):
        return 2
    return 1 if len(terms) > 1 and terms & words else 0


def rank_dishes(restaurants, menus, plan: SearchPlan, profile, meal: str | None, weather_terms: tuple[str, ...] | None = None):
    candidates = []
    intent = plan.intent
    for restaurant in restaurants:
        if plan.venue and restaurant["name"].casefold() != plan.venue.casefold():
            continue
        for dish in menus.get(restaurant["id"], []):
            if not eligible_dish(dish, profile, plan):
                continue
            if plan.spice == "spicy" and dish["spice_level"] < 3:
                continue
            if plan.spice == "mild" and dish["spice_level"] > 2:
                continue
            eta = dish["prep_minutes"] + (restaurant.get("travel_minutes") or 0)
            if intent.max_eta is not None and eta > intent.max_eta:
                continue
            total = calculate_order_totals(dish["price"] * plan.quantity).total
            if intent.max_price is not None and total > intent.max_price:
                continue
            if meal and not any(word in dish["name"].lower() for word in MEALS[meal]):
                continue
            weather_match = int(bool(weather_terms and any(word in dish["name"].lower() for word in weather_terms)))
            level = match_level(intent.query, dish["name"])
            if not level:
                continue
            within_default = profile is None or total <= profile.budget
            # Exact dish matches remain the primary ranking signal. Weather is
            # a secondary boost so a weather suggestion still feels relevant
            # without allowing it to override a direct food request.
            rank = (level, weather_match, within_default, restaurant["rating"], dish["rating"], -total)
            candidates.append((rank, restaurant, dish, eta, total))
    candidates.sort(key=lambda candidate: candidate[0], reverse=True)
    results = {}
    for rank, restaurant, dish, eta, total in candidates:
        if rank[0] != candidates[0][0][0]:
            break
        if restaurant["id"] in results:
            continue
        plan.alternative = rank[0] == 1
        results[restaurant["id"]] = GenieRestaurantResult(
            **{**restaurant, "estimated_eta_minutes": eta},
            featured_dish=GenieFeaturedDish(id=dish["id"], name=dish["name"], price=dish["price"],
                                          quantity=plan.quantity, estimated_total=total),
        )
        if len(results) == (3 if meal else 6):
            break
    return list(results.values())
