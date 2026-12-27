"""Genie chat regressions with no live provider, database or order placement."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from app.modules.cart.service import CartRestaurantConflict
from app.modules.confirmation.schemas import OrderPreviewResponse
from app.modules.genie import router
from app.modules.genie.ai import GenieIntent, correct_food_spelling
from app.modules.genie.schemas import GenieAgentRequest, GenieRecommendationInput
from app.modules.genie.search import SearchPlan, plan_search, rank_dishes
from app.modules.genie.selection import cart_lines


VENUE = dict(id="R1", name="Kitchen 1", city="Bengaluru", cuisine="Chinese",
             price_band=1, is_open=True, rating=4.6, travel_minutes=8)
DISH = dict(id="D1", name="Schezwan Fried Rice", price=228, rating=4.7,
            spice_level=4, veg_type="veg", jain_friendly=False, prep_minutes=18, allergens=["soy"])
PROFILE = SimpleNamespace(diet="veg", city="Bengaluru", address="Home", budget=400, allergens=[])


class ConversationFilters(TestCase):
    def test_spicy_vegetarian_full_price_and_actual_eta(self):
        prompt = "order something spicy under 300 that arrives in 30 minutes, no peanuts, i am vegetarian"
        plan = plan_search(prompt, GenieIntent(query="something spicy"), {}, [])
        self.assertEqual(plan.intent.query, "")
        self.assertEqual(plan.intent.max_eta, 30)
        self.assertEqual(plan.intent.max_price, 300)
        self.assertEqual(plan.excluded, ["peanut"])
        for unsafe in ({"price": 272}, {"allergens": ["peanut"]}, {"veg_type": "nonveg"},
                       {"prep_minutes": 25}, {"spice_level": 1}):
            with self.subTest(unsafe=unsafe):
                rows = rank_dishes([VENUE], {"R1": [dict(DISH, **unsafe)]}, plan, PROFILE, None)
                self.assertEqual(rows, [])
        card = rank_dishes([VENUE], {"R1": [DISH]}, plan, PROFILE, None)[0]
        self.assertEqual(card.estimated_eta_minutes, 26)
        self.assertEqual(card.featured_dish.estimated_total, 279)

    def test_city_refinement_keeps_food_quantity_and_allergy(self):
        prior = plan_search("chicken biryani for two", GenieIntent(), {}, [])
        state = {"search": prior.model_dump_json()}
        updated = plan_search("in mumbai without peanuts and dairy", GenieIntent(city="delhi"), state, [])
        self.assertEqual(updated.intent.city, "mumbai")
        self.assertEqual(updated.intent.query, "chicken biryani")
        self.assertEqual(updated.quantity, 2)
        self.assertEqual(updated.excluded, ["dairy", "peanut"])

    def test_explicit_limit_applies_to_all_portions(self):
        plan = plan_search("order two fried rice under 400", GenieIntent(), {}, [])
        self.assertFalse(rank_dishes([VENUE], {"R1": [DISH]}, plan, PROFILE, None))

    def test_pronoun_resolves_only_to_a_real_cart_line(self):
        lines = [SimpleNamespace(dish_id="D1", dish_name="Paneer Tikka"),
                 SimpleNamespace(dish_id="D2", dish_name="Paneer Chilli")]
        cart = SimpleNamespace(items=lines)
        self.assertEqual(cart_lines(cart, "the paneer", "D1"), lines)
        self.assertEqual(cart_lines(cart, "it", "D2"), [lines[1]])
        self.assertFalse(cart_lines(cart, "it", "removed"))


class AgentTurns(IsolatedAsyncioTestCase):
    async def test_office_quantity_alternative_and_two_approvals(self):
        user = SimpleNamespace(id=uuid4())
        db = AsyncMock()
        db.get.return_value = SimpleNamespace(**{**vars(PROFILE), "city": "Pune"})
        venue = dict(VENUE, city="Pune")
        dish = dict(DISH, name="Kadai Paneer")
        prompt = "order 10 paneer biryanis for the office"
        self.assertIn("biryani", correct_food_spelling(prompt))
        card = GenieRecommendationInput(id="D1", name=dish["name"], price=228, rating=4.6, restaurant_name=venue["name"])
        bill = OrderPreviewResponse(
            confirmation_id=uuid4(), cart_id=uuid4(), restaurant_id="R1",
            items=[dict(dish_id="D1", dish_name=card.name, quantity=10, unit_price=228, line_total=2280)],
            subtotal=2280, tax_amount=114, delivery_fee=0, total_amount=2394,
            requires_second_confirmation=True, expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        )
        with (
            patch.object(router, "interpret_prompt", return_value=GenieIntent(query="paneer biryani")),
            patch.object(router, "search_restaurants_tool", return_value={"restaurants": [venue]}),
            patch.object(router, "get_menus_tool", return_value={"R1": [dish]}),
            patch.object(router, "_current_cards", return_value=[card]),
            patch.object(router, "add_to_cart_tool") as add,
            patch.object(router, "preview_user_order", return_value=bill),
            patch.object(router, "confirm_high_value_order", return_value=SimpleNamespace(
                total_amount=2394, second_confirmation_id=uuid4())),
            patch.object(router, "place_user_order", return_value=SimpleNamespace(id=uuid4(), eta_minutes=30)) as place,
        ):
            first = await router.genie_agent(GenieAgentRequest(prompt=prompt), user, db)
            self.assertIn("instead", first.reply)
            self.assertEqual(first.restaurants[0].featured_dish.quantity, 10)
            add.assert_not_awaited()
            review = await router.genie_agent(GenieAgentRequest(
                prompt="Add option 1", recommendations=[card], state=first.state), user, db)
            self.assertEqual(add.await_args.args[3], 10)
            self.assertEqual(review.tool_calls, ["add_to_cart", "preview_order"])
            self.assertTrue(review.preview.requires_second_confirmation)
            second = await router.genie_agent(GenieAgentRequest(prompt="yes", state=review.state), user, db)
            place.assert_not_awaited()
            self.assertIn("yes again", second.reply)
            result = await router.genie_agent(GenieAgentRequest(prompt="haan", state=second.state), user, db)
            self.assertTrue(result.placed_order_id)
            place.assert_awaited_once()

    async def test_ambiguous_quantity_cannot_change_cart(self):
        user = SimpleNamespace(id=uuid4())
        with (
            patch.object(router, "view_user_cart", return_value=SimpleNamespace(items=[])),
            patch.object(router, "update_cart_item") as update,
        ):
            result = await router.genie_agent(GenieAgentRequest(prompt="make it two"), user, AsyncMock())
            self.assertEqual(result.action, "clarify")
            self.assertIn("?", result.reply)
            update.assert_not_awaited()

    async def test_other_restaurant_waits_for_replacement_permission(self):
        user = SimpleNamespace(id=uuid4())
        db = AsyncMock()
        db.get.return_value = PROFILE
        card = GenieRecommendationInput(id="D1", name=DISH["name"], price=228,
                                       rating=4.6, restaurant_name=VENUE["name"])
        original = SimpleNamespace(items=[SimpleNamespace(dish_id="D2")])
        bill = OrderPreviewResponse(
            confirmation_id=uuid4(), cart_id=uuid4(), restaurant_id="R1",
            items=[dict(dish_id="D1", dish_name=card.name, quantity=1, unit_price=228, line_total=228)],
            subtotal=228, tax_amount=11, delivery_fee=40, total_amount=279,
            requires_second_confirmation=False, expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        )
        with (
            patch.object(router, "_current_cards", return_value=[card]),
            patch.object(router, "add_to_cart_tool", side_effect=[CartRestaurantConflict(), {}]),
            patch.object(router, "view_user_cart", return_value=original),
            patch.object(router, "remove_cart_item") as remove,
            patch.object(router, "preview_user_order", return_value=bill) as preview,
            patch.object(router, "place_user_order") as place,
        ):
            asked = await router.genie_agent(GenieAgentRequest(
                prompt="add option 1", recommendations=[card]), user, db)
            self.assertEqual(asked.state["pending_dish"], card.id)
            remove.assert_not_awaited()
            preview.assert_not_awaited()
            reviewed = await router.genie_agent(GenieAgentRequest(
                prompt="replace my cart", recommendations=[card], state=asked.state), user, db)
            remove.assert_awaited_once_with(db, user.id, "D2", commit=False)
            self.assertEqual(reviewed.preview.total_amount, 279)
            place.assert_not_awaited()

